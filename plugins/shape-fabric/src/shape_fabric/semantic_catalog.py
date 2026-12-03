"""Declared semantic model metadata from local or Fabric TMDL definition parts."""

from __future__ import annotations

import base64
import binascii
import re
from collections.abc import Callable, Iterable, Mapping
from dataclasses import replace
from pathlib import Path, PurePosixPath
from typing import Any

import pyarrow as pa  # type: ignore[import-untyped]

from shape.errors import ShapeError
from shape.importers.core import ImportFormatError
from shape.importers.tmdl import Node, parse_tmdl, read_name, split_ref
from shape.plugins.schemes import local_path
from shape.scale.http import HttpError, Transport

from .semantic_source import ColumnInfo, arrow_type, to_schema

SHAPE_API = "1.0"
_MAX_PARTS = 5_000
_MAX_ENCODED_BYTES = 32 * 1024 * 1024
_QUOTED_PROPERTY = re.compile(r'"(?:[^"]|"")*"')


def _fail(node: Node, message: str) -> ImportFormatError:
    return ImportFormatError(message, file=node.file, line=node.line, element=node.keyword)


def _named(nodes: Iterable[Node], kind: str) -> dict[str, Node]:
    found: dict[str, Node] = {}
    names: set[str] = set()
    for node in nodes:
        if node.keyword != kind:
            continue
        if not node.name or node.name.casefold() in names:
            raise _fail(node, f"missing or duplicate {kind} name")
        names.add(node.name.casefold())
        found[node.name] = node
    return found


def _declarations(nodes: Iterable[Node], kind: str) -> dict[str, Node]:
    """Combine declarations of a model object split across TMDL documents."""
    by_name: dict[str, Node] = {}
    seen_files: dict[str, set[str]] = {}
    for node in nodes:
        if node.keyword != kind:
            continue
        key = node.name.casefold()
        files = seen_files.setdefault(key, set())
        if not key or node.file in files:
            raise _fail(node, f"missing or duplicate {kind} name")
        files.add(node.file)
        prior = by_name.get(key)
        if prior is not None:
            children = {(c.keyword.casefold(), c.name.casefold()) for c in prior.children}
            for child in node.children:
                if (child.keyword.casefold(), child.name.casefold()) in children:
                    raise _fail(child, f"duplicate {child.keyword} in partial {kind} declaration")
            node = replace(prior, children=[*prior.children, *node.children])
        by_name[key] = node
    return {node.name: node for node in by_name.values()}


def _text_property(node: Node, key: str) -> str | None:
    value = node.prop(key)
    if value is None or not value.startswith('"'):
        return value
    if not _QUOTED_PROPERTY.fullmatch(value):
        raise _fail(node, f"invalid quoted {key}")
    return value[1:-1].replace('""', '"')


def _property_flag(node: Node, key: str, *, default: bool = False) -> bool:
    value = node.prop(key)
    if value is not None:
        if value.lower() not in {"true", "false"}:
            raise _fail(node, f"{key} must be true or false")
        return value.lower() == "true"
    return node.has_flag(key) or default


def _columns(table: Node, omissions: list[dict[str, str]]) -> dict[str, dict[str, Any]]:
    result = {}
    for name, node in _named(table.children, "column").items():
        data_type = node.prop("dataType") or ""
        fmt = _text_property(node, "formatString") or ""
        if arrow_type(data_type) is None:
            omissions.append(
                {
                    "element": f"{table.name}/{name}",
                    "reason": "Arrow type unavailable; schema uses string",
                }
            )
        result[name] = {
            "data_type": data_type,
            "hidden": _property_flag(node, "isHidden"),
            "expression": node.expr,
            "format_string": fmt,
        }
    return result


def _reference_name(node: Node, key: str) -> str | None:
    value = node.prop(key)
    if value is None:
        return None
    name, tail = read_name(value, node.file, node.line)
    if not name or tail.strip():
        raise _fail(node, f"invalid {key} name")
    return name


def _table(table: Node, omissions: list[dict[str, str]]) -> dict[str, Any]:
    supported = {"column", "measure", "hierarchy", "partition", "isHidden"}
    for child in table.children:
        if child.keyword not in supported and (child.name or child.children):
            omissions.append(
                {
                    "element": f"{table.name}/{child.keyword} {child.name}".rstrip(),
                    "reason": "table metadata is outside the catalog surface",
                }
            )
    columns = _columns(table, omissions)
    hierarchies = {}
    for name, hierarchy in _named(table.children, "hierarchy").items():
        levels = []
        for level_name, node in _named(hierarchy.children, "level").items():
            column = _reference_name(node, "column")
            if column not in columns:
                raise _fail(node, "hierarchy level names an unknown column")
            levels.append({"name": level_name, "column": column})
        hierarchies[name] = {"levels": levels, "hidden": _property_flag(hierarchy, "isHidden")}
    return {
        "hidden": _property_flag(table, "isHidden"),
        "columns": columns,
        "measures": {
            name: {
                "expression": node.expr,
                "format_string": _text_property(node, "formatString"),
                "display_folder": _text_property(node, "displayFolder"),
                "hidden": _property_flag(node, "isHidden"),
            }
            for name, node in _named(table.children, "measure").items()
        },
        "hierarchies": hierarchies,
        "partitions": {
            name: {
                "kind": node.expr,
                "mode": node.prop("mode"),
                "expression": next(
                    (
                        source.expr or source.value
                        for source in node.children
                        if source.keyword == "source"
                    ),
                    None,
                ),
            }
            for name, node in _named(table.children, "partition").items()
        },
    }


def _relationship(node: Node, tables: dict[str, Any]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for side, default in (("from", "many"), ("to", "one")):
        value = node.prop(f"{side}Column")
        if value is None:
            raise _fail(node, f"relationship has no {side}Column")
        table, column = split_ref(value, node.file, node.line, "relationship")
        if table not in tables or column not in tables[table]["columns"]:
            raise _fail(node, f"relationship names an unknown {side} column")
        cardinality = (node.prop(f"{side}Cardinality") or default).lower()
        if cardinality not in {"one", "many"}:
            raise _fail(node, "relationship cardinality must be one or many")
        result.update(
            {f"{side}_table": table, f"{side}_column": column, f"{side}_cardinality": cardinality}
        )
    result["active"] = _property_flag(node, "isActive", default=True)
    result["cross_filter_direction"] = node.prop("crossFilteringBehavior") or "oneDirection"
    return result


def _role(node: Node, omissions: list[dict[str, str]]) -> dict[str, Any]:
    if any(c.keyword not in {"modelPermission", "tablePermission"} for c in node.children):
        omissions.append(
            {
                "element": f"role {node.name}",
                "reason": "only model and table permissions are captured",
            }
        )
    return {
        "model_permission": node.prop("modelPermission"),
        "table_permissions": {
            name: permission.expr
            for name, permission in _named(node.children, "tablePermission").items()
        },
    }


def catalog_from_tmdl(files: Mapping[str, str], name: str) -> dict[str, Any]:
    """Build a metadata catalog without cleaning names or evaluating expressions."""
    try:
        nodes = [
            node
            for file, source in sorted(files.items())
            for node in parse_tmdl(source, file, preserve_expressions=True)
        ]
        omissions: list[dict[str, str]] = []
        for node in nodes:
            if node.keyword == "database" and node.name:
                name = node.name
            elif node.keyword not in {
                "model",
                "table",
                "relationship",
                "role",
            } and not node.keyword.startswith("ref "):
                omissions.append(
                    {
                        "element": f"{node.keyword} {node.name}".strip(),
                        "reason": "model metadata is outside the catalog surface",
                    }
                )
            if node.keyword == "model":
                for child in node.children:
                    if child.name and not child.keyword.startswith("ref "):
                        omissions.append(
                            {
                                "element": f"{child.keyword} {child.name}",
                                "reason": "model metadata is outside the catalog surface",
                            }
                        )
        tables = {
            name: _table(node, omissions) for name, node in _declarations(nodes, "table").items()
        }
        if not tables:
            raise ShapeError("the TMDL definition contains no tables")
        return {
            "name": name,
            "tables": tables,
            "relationships": {
                name: _relationship(node, tables)
                for name, node in _declarations(nodes, "relationship").items()
            },
            "roles": {
                name: _role(node, omissions) for name, node in _declarations(nodes, "role").items()
            },
            "omissions": omissions,
        }
    except ImportFormatError as exc:
        raise ShapeError(str(exc)) from None
    except RecursionError:
        raise ShapeError("the TMDL definition nesting is too deep") from None


def decode_definition(document: Any) -> dict[str, str]:
    """Validate the Get Definition response and keep its files entirely in memory."""
    if not isinstance(document, dict) or not isinstance(document.get("definition"), dict):
        raise ShapeError("Fabric returned no semantic model definition")
    parts = document["definition"].get("parts")
    if not isinstance(parts, list) or not parts or len(parts) > _MAX_PARTS:
        raise ShapeError("Fabric returned an invalid semantic model definition parts list")
    paths: set[str] = set()
    files: dict[str, str] = {}
    encoded = 0
    for part in parts:
        if not isinstance(part, dict) or not isinstance(part.get("path"), str):
            raise ShapeError("Fabric returned an invalid definition part path")
        path = part["path"]
        if (
            any(p in {"", ".", ".."} for p in path.split("/"))
            or any(ord(ch) < 32 or ch in "\\:" for ch in path)
            or path.casefold() in paths
        ):
            raise ShapeError("Fabric returned an unsafe or duplicate definition part path")
        paths.add(path.casefold())
        if PurePosixPath(path).suffix.lower() != ".tmdl":
            continue
        payload = part.get("payload")
        if part.get("payloadType") != "InlineBase64" or not isinstance(payload, str):
            raise ShapeError("Fabric returned a TMDL part without an inline base64 payload")
        encoded += len(payload)
        if encoded > _MAX_ENCODED_BYTES:
            raise ShapeError("the semantic model definition exceeds the size limit")
        try:
            files[path] = base64.b64decode(payload, validate=True).decode("utf-8-sig")
        except (binascii.Error, ValueError):
            raise ShapeError(
                "Fabric returned invalid base64 or UTF-8 in a TMDL definition part"
            ) from None
    if not files:
        raise ShapeError("the Fabric definition returned no TMDL parts")
    return files


def _folder(uri: str | Path) -> Path:
    text = str(uri)
    if text.startswith("tmdl://"):
        text = "file" + text[len("tmdl") :]
    path = local_path(text)
    if path.is_file() and path.suffix.lower() == ".pbip":
        path = path.parent
    if not path.is_dir():
        raise ShapeError("use a TMDL definition directory or Power BI project folder")
    models = sorted(folder for folder in path.glob("*.SemanticModel") if folder.is_dir())
    if len(models) > 1:
        raise ShapeError("the Power BI project has multiple semantic model folders; select one")
    return models[0] if models else path


class TmdlSource:
    """Read a TMDL definition or Power BI project folder as declared metadata."""

    name = "tmdl"
    schemes = ("tmdl",)

    def can_open(self, uri: str) -> bool:
        return uri.startswith("tmdl://")

    def read_catalog(self, uri: str | Path) -> dict[str, Any]:
        model = _folder(uri)
        root = model / "definition" if (model / "definition").is_dir() else model
        try:
            files = {}
            base = root.resolve()
            for file in sorted(root.rglob("*.tmdl")):
                if not file.resolve().is_relative_to(base):
                    raise ShapeError("a TMDL file resolves outside the definition directory")
                files[file.relative_to(root).as_posix()] = file.read_text(encoding="utf-8-sig")
        except (OSError, UnicodeError) as exc:
            raise ShapeError("could not read a UTF-8 TMDL definition file") from exc
        if not files:
            raise ShapeError("no .tmdl files found in the semantic model definition")
        return catalog_from_tmdl(files, model.name.removesuffix(".SemanticModel"))

    def schema(self, uri: str | Path, *, table: str) -> pa.Schema:
        metadata = self.read_catalog(uri)["tables"]
        if table not in metadata:
            raise ShapeError(f"the TMDL definition has no table {table!r}")
        return to_schema(
            [
                ColumnInfo(
                    name,
                    col["data_type"],
                    col["hidden"],
                    arrow_type(col["data_type"]),
                )
                for name, col in metadata[table]["columns"].items()
            ]
        )

    def read(self, uri: str | Path, **options: Any) -> Iterable[pa.RecordBatch]:
        raise ShapeError(
            "TMDL describes partitions; reading rows requires a backing source or deployed model"
        )


def _workspace_credential(options: dict[str, Any]) -> Any:
    from .auth import AuthSettings, build_credential
    from .errors import AuthError

    unknown = set(options) - {"credential", "auth", "tenant_id", "client_id", "client_secret"}
    if unknown:
        raise ShapeError("workspace catalogs take a Fabric credential or sign-in settings")
    if "credential" in options:
        if len(options) != 1 or options["credential"] is None:
            raise ShapeError("supply either credential or Fabric sign-in settings")
        return options["credential"]
    mode = options.get("auth", "fabric")
    if mode not in ("fabric", "cli", "msi", "spn", "device-code"):
        raise ShapeError(
            "workspace catalogs need Fabric, CLI, managed identity or service principal sign-in"
        )
    if mode != "spn" and {"tenant_id", "client_id", "client_secret"} & options.keys():
        raise ShapeError("service principal settings require auth='spn'")
    try:
        return build_credential(
            AuthSettings(
                mode=mode,
                tenant_id=options.get("tenant_id"),
                client_id=options.get("client_id"),
                client_secret=options.get("client_secret"),
            )
        )
    except AuthError as exc:
        raise ShapeError(str(exc)) from None


def workspace_catalog(
    workspace: str,
    model: str | None,
    options: dict[str, Any],
    transport: Transport | None,
    sleep: Callable[[float], None],
) -> dict[str, Any]:
    """Discover semantic models and read TMDL using the Fabric REST identity."""
    from .errors import AuthError
    from .fabric_api import FabricApi, FabricApiError, OperationUrlError, is_guid

    try:
        api = FabricApi(_workspace_credential(options), transport=transport, sleep=sleep)
        workspace_id = api.resolve_workspace(workspace)
        model_id = model if model and is_guid(model) else None
        if model_id is None:
            models = []
            for item in api.list_items(workspace_id, "SemanticModel"):
                ident, label = item.get("id"), item.get("displayName")
                if (
                    not isinstance(ident, str)
                    or not is_guid(ident)
                    or not isinstance(label, str)
                    or not label
                    or item.get("type") != "SemanticModel"
                ):
                    raise ShapeError("Fabric returned an invalid semantic model item")
                models.append({"id": ident, "name": label})
            if model is None:
                return {"workspace_id": workspace_id, "models": models}
            ids = [item["id"] for item in models if item["name"] == model]
            if len(ids) != 1:
                raise ShapeError("select a visible, unambiguous semantic model by item ID")
            model_id = ids[0]
        definition = api.semantic_model_definition(workspace_id, model_id)
    except OperationUrlError:
        raise ShapeError(
            "Fabric returned an invalid semantic model definition operation URL"
        ) from None
    except HttpError as exc:
        if exc.status in (401, 403):
            raise ShapeError(
                "semantic model catalog access denied; check workspace access and read and write "
                "permissions for Get Definition"
            ) from None
        raise ShapeError(
            f"Fabric semantic model catalog request failed (HTTP {exc.status})"
        ) from None
    except AuthError:
        raise ShapeError(
            "Fabric semantic model catalog sign-in failed; check the configured identity"
        ) from None
    except (FabricApiError, OSError, ValueError):
        raise ShapeError(
            "Fabric semantic model catalog failed; check the workspace ID and definition status"
        ) from None
    return {
        "workspace_id": workspace_id,
        "model_id": model_id,
        **catalog_from_tmdl(decode_definition(definition), model or model_id),
    }
