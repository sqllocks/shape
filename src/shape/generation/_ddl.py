"""Internal DDL rendering for contract, design and SQL script outputs."""

from __future__ import annotations

import math
import re
from collections.abc import Mapping
from typing import Any

import pyarrow as pa  # type: ignore[import-untyped]
import pyarrow.types as pat  # type: ignore[import-untyped]

from shape.generation.write_constraints import ConstraintDDL
from shape.security.sqltext import check_identifier

FABRIC_WAREHOUSE = "tsql-fabric-warehouse"
DIALECTS = ("tsql", FABRIC_WAREHOUSE, "postgres", "mysql")
NO_CONSTRAINTS = ConstraintDDL((), (), (), {}, ())
_LINE_BREAK = re.compile(r"[\r\n]")


def base_dialect(dialect: str) -> str:
    return "tsql" if dialect == FABRIC_WAREHOUSE else dialect


def script_comment(text: str) -> str:
    """Keep text on a single comment line."""
    return " ".join(str(text).splitlines())


def quote_identifier(name: str, dialect: str, *, strict: bool = True) -> str:
    """Quote a name using the source's established control-character policy.

    The SQL sink accepts controls except CR/LF in T-SQL names. Designs and
    contracts validate their table names and constraint identifiers strictly.
    """
    if strict:
        check_identifier(name)
    elif dialect.startswith("tsql") and _LINE_BREAK.search(name):
        raise ValueError(
            f"name {name!r} contains a line break, which a T-SQL script cannot hold "
            "(a line that starts with GO would end the batch inside the name)"
        )
    if dialect == "postgres":
        return '"' + name.replace('"', '""') + '"'
    if dialect == "mysql":
        return "`" + name.replace("`", "``") + "`"
    return "[" + name.replace("]", "]]") + "]"


def qualified_name(table: str, schema: str | None, dialect: str, *, strict: bool = True) -> str:
    prefix = quote_identifier(schema, dialect, strict=strict) + "." if schema else ""
    return prefix + quote_identifier(table, dialect, strict=strict)


def unique_constraint(name: str, columns: str, *, fabric: bool) -> str:
    if fabric:
        return f"CONSTRAINT {name} UNIQUE NONCLUSTERED ({columns}) NOT ENFORCED"
    return f"CONSTRAINT {name} UNIQUE ({columns})"


def check_constraint(name: str, expression: str) -> str:
    return f"CONSTRAINT {name} CHECK ({expression})"


def foreign_key_constraint(
    name: str, columns: str, parent: str, parent_columns: str, *, fabric: bool
) -> str:
    suffix = " NOT ENFORCED" if fabric else ""
    return (
        f"CONSTRAINT {name} FOREIGN KEY ({columns}) REFERENCES {parent} ({parent_columns}){suffix}"
    )


def alter_table_add(qualified: str, clause: str, *, use_go: bool) -> str:
    return f"ALTER TABLE {qualified} ADD {clause};" + ("\nGO" if use_go else "")


_TYPES: dict[str, dict[str, str]] = {
    "tsql": {
        "integer": "BIGINT",
        "string": "NVARCHAR({length})",
        "decimal": "DECIMAL({precision},{scale})",
        "timestamp": "DATETIME2",
        "boolean": "BIT",
        "uuid": "UNIQUEIDENTIFIER",
        "float": "FLOAT",
        "date": "DATE",
        "time": "TIME",
        "binary": "VARBINARY(MAX)",
    },
    "tsql-fabric-warehouse": {
        "integer": "BIGINT",
        "string": "VARCHAR({length})",
        "decimal": "DECIMAL({precision},{scale})",
        "timestamp": "DATETIME2(6)",
        "boolean": "BIT",
        "uuid": "VARCHAR(36)",
        "float": "FLOAT",
        "date": "DATE",
        "time": "TIME(6)",
        "binary": "VARBINARY(8000)",
    },
    "postgres": {
        "integer": "BIGINT",
        "string": "VARCHAR({length})",
        "decimal": "NUMERIC({precision},{scale})",
        "timestamp": "TIMESTAMP",
        "boolean": "BOOLEAN",
        "uuid": "UUID",
        "float": "DOUBLE PRECISION",
        "date": "DATE",
        "time": "TIME",
        "binary": "BYTEA",
    },
    "mysql": {
        "integer": "BIGINT",
        "string": "VARCHAR({length})",
        "decimal": "DECIMAL({precision},{scale})",
        "timestamp": "DATETIME(6)",
        "boolean": "TINYINT(1)",
        "uuid": "CHAR(36)",
        "float": "DOUBLE",
        "date": "DATE",
        "time": "TIME(6)",
        "binary": "LONGBLOB",
    },
}


def _logical_type(arrow_type: pa.DataType) -> str:
    if pat.is_boolean(arrow_type):
        return "boolean"
    if pat.is_integer(arrow_type):
        return "integer"
    if pat.is_floating(arrow_type):
        return "float"
    if pat.is_decimal(arrow_type):
        return "decimal"
    if pat.is_timestamp(arrow_type):
        return "timestamp"
    if pat.is_date(arrow_type):
        return "date"
    if pat.is_time(arrow_type):
        return "time"
    if pat.is_binary(arrow_type) or pat.is_large_binary(arrow_type):
        return "binary"
    return "string"


def _dimension(value: Any, what: str) -> int:
    """A length, precision or scale goes into DDL text: it must be a non-negative integer."""
    if (
        isinstance(value, bool)
        or not isinstance(value, int | float)
        or not math.isfinite(value)
        or value != int(value)
        or value < 0
    ):
        raise ValueError(f"column {what} must be a non-negative integer, got {value!r}")
    return int(value)


def _identity_number(value: Any, what: str) -> int:
    """An identity seed or increment goes into DDL text: it must be an integer."""
    if isinstance(value, bool) or not isinstance(value, int | float) or value != int(value):
        raise ValueError(f"column {what} must be an integer, got {value!r}")
    return int(value)


def _column_type(
    field: pa.Field, meta: Mapping[str, Any], dialect: str, *, key: bool = False
) -> str:
    """Resolve a declared column without inspecting data or guessing decimal dimensions."""
    t = field.type
    if pat.is_dictionary(t):
        t = t.value_type
    logical = str(meta.get("type") or _logical_type(t))
    metadata = field.metadata or {}
    if logical == "uuid" or any(metadata.get(k) == b"uuid" for k in (b"shape.type", b"type")):
        return _TYPES[dialect]["uuid"]
    if pat.is_decimal(t) or logical == "decimal":
        precision = t.precision if pat.is_decimal(t) else meta.get("precision")
        scale = t.scale if pat.is_decimal(t) else meta.get("scale")
        try:
            p = _dimension(precision, "precision")
            if (
                dialect == "postgres"
                and isinstance(scale, int | float)
                and not isinstance(scale, bool)
            ):
                s = _dimension(abs(scale), "scale") * (-1 if scale < 0 else 1)
            else:
                s = _dimension(scale, "scale")
        except ValueError as exc:
            raise ValueError(f"column {field.name!r}: {exc}") from None
        cap = {"postgres": 1000, "mysql": 65, "tsql": 38, "tsql-fabric-warehouse": 38}[dialect]
        valid_scale = (
            -1000 <= s <= 1000
            if dialect == "postgres"
            else 0 <= s <= min(p, 30 if dialect == "mysql" else p)
        )
        if not 1 <= p <= cap or not valid_scale:
            raise ValueError(f"column {field.name!r}: invalid decimal precision/scale ({p},{s})")
        return _TYPES[dialect]["decimal"].format(precision=p, scale=s)
    if logical == "integer":
        if not pat.is_integer(t):
            return "BIGINT"
        bits = t.bit_width
        if pat.is_unsigned_integer(t):
            if bits == 64:
                return "NUMERIC(20,0)" if dialect == "postgres" else "DECIMAL(20,0)"
            if bits == 8 and dialect == "tsql":
                return "TINYINT"
            bits *= 2
        maps = {
            "tsql": {8: "SMALLINT", 16: "SMALLINT", 32: "INT", 64: "BIGINT"},
            "tsql-fabric-warehouse": {8: "SMALLINT", 16: "SMALLINT", 32: "INT", 64: "BIGINT"},
            "postgres": {8: "SMALLINT", 16: "SMALLINT", 32: "INTEGER", 64: "BIGINT"},
            "mysql": {8: "TINYINT", 16: "SMALLINT", 32: "INT", 64: "BIGINT"},
        }
        return maps[dialect][bits]
    if logical == "float" and pat.is_floating(t) and t.bit_width <= 32:
        return "FLOAT" if dialect == "mysql" else "REAL"
    if pat.is_timestamp(t) or pat.is_time(t):
        precision = min({"s": 0, "ms": 3, "us": 6, "ns": 9}[t.unit], 7 if dialect == "tsql" else 6)
        if pat.is_time(t):
            return f"TIME({precision})"
        if t.tz is not None:
            prefix = {
                "tsql": "DATETIMEOFFSET",
                "tsql-fabric-warehouse": "DATETIME2",
                "postgres": "TIMESTAMPTZ",
                "mysql": "TIMESTAMP",
            }[dialect]
            if dialect == "tsql-fabric-warehouse":
                precision = 6
        else:
            prefix = {
                "tsql": "DATETIME2",
                "tsql-fabric-warehouse": "DATETIME2",
                "postgres": "TIMESTAMP",
                "mysql": "DATETIME",
            }[dialect]
        return f"{prefix}({precision})"
    if logical == "string" or logical not in _TYPES[dialect]:
        length = meta.get("max_length")
        if length is None and not (pat.is_string(t) or pat.is_large_string(t)):
            return _TYPES[dialect]["string"].format(length=255)
        if length is None:
            if key and dialect.startswith("tsql"):
                raise ValueError(
                    f"column {field.name!r}: indexed string requires explicit max_length"
                )
            return {
                "tsql": "NVARCHAR(MAX)",
                "tsql-fabric-warehouse": "VARCHAR(MAX)",
                "postgres": "TEXT",
                "mysql": "TEXT",
            }[dialect]
        try:
            length = _dimension(length, "max_length")
        except ValueError as exc:
            raise ValueError(f"column {field.name!r}: {exc}") from None
        if length < 1:
            raise ValueError(f"column {field.name!r}: max_length must be positive")
        limit = {"tsql": 4000, "tsql-fabric-warehouse": 8000}.get(dialect)
        if limit is not None and length > limit:
            if key:
                raise ValueError(
                    f"column {field.name!r}: indexed string max_length {length} exceeds {limit}"
                )
            return "NVARCHAR(MAX)" if dialect == "tsql" else "VARCHAR(MAX)"
        return _TYPES[dialect]["string"].format(length=length)
    return _TYPES[dialect][logical]


def render_table(
    table: str,
    qualified: str,
    schema: pa.Schema,
    meta: Mapping[str, Mapping[str, Any]],
    key: list[str],
    dialect: str,
    *,
    drop: bool,
    use_go: bool,
    constraints: ConstraintDDL = NO_CONSTRAINTS,
    legacy_design_types: bool = False,
) -> str:
    """Render a table and any associated ALTER statements in script order."""

    def q(name: str) -> str:
        return quote_identifier(name, dialect, strict=False)

    lines = ["-- NOTE: " + script_comment(note) for note in constraints.notes]
    fabric = dialect == FABRIC_WAREHOUSE
    if drop:
        if dialect == "tsql":
            name_literal = qualified.replace("'", "''")
            lines += [
                f"IF OBJECT_ID('{name_literal}', 'U') IS NOT NULL",
                f"    DROP TABLE {qualified};",
            ]
        else:
            suffix = " CASCADE" if dialect == "postgres" else ""
            lines.append(f"DROP TABLE IF EXISTS {qualified}{suffix};")
        lines.append("GO" if use_go else "")
    if fabric and key:
        lines.append("-- NOTE: Fabric Warehouse does not enforce PRIMARY KEY constraints;")
        lines.append(
            f"-- {script_comment(', '.join(q(c) for c in key))} is the logical primary key."
        )
    lines.append(f"CREATE TABLE {qualified} (")
    defs = []
    indexed = set(key) | constraints.unique_columns
    for field in schema:
        info = meta.get(field.name, {})
        default_nullable = field.nullable if dialect in ("tsql", FABRIC_WAREHOUSE) else True
        nullable = bool(info.get("nullable", default_nullable)) and field.name not in key
        sql_type = _column_type(field, info, dialect, key=field.name in indexed)
        if legacy_design_types:
            # Presentation only: canonical validation above must always run first.
            logical = str(info.get("type") or _logical_type(field.type))
            template = _TYPES[dialect].get(logical, _TYPES[dialect]["string"])
            sql_type = template.format(
                length=info.get("max_length") or 255,
                precision=info.get("precision") or 18,
                scale=info.get("scale") if info.get("scale") is not None else 2,
            )
        if field.name in constraints.defaults:
            sql_type += f" DEFAULT {constraints.defaults[field.name]}"
        if info.get("identity") and (dialect == "tsql" or fabric):
            spec = info["identity"] if isinstance(info["identity"], Mapping) else {}
            seed = _identity_number(spec.get("start", 1), "identity start")
            step = _identity_number(spec.get("step", 1), "identity step")
            if fabric:
                if (seed, step) != (1, 1):
                    raise ValueError(
                        "Fabric Warehouse does not support a custom identity seed or increment"
                    )
                if not pat.is_int64(field.type):
                    raise ValueError("Fabric Warehouse IDENTITY requires a bigint column")
                sql_type = "BIGINT IDENTITY"
                nullable = False
            else:
                sql_type = f"BIGINT IDENTITY({seed}, {step})"
        defs.append(f"    {q(field.name):<30} {sql_type:<20} {'NULL' if nullable else 'NOT NULL'}")
    if key and not fabric:
        cols = ", ".join(q(c) for c in key)
        defs.append(
            f"    PRIMARY KEY ({cols})"
            if dialect == "mysql"
            else f"    CONSTRAINT {q('PK_' + table)} PRIMARY KEY ({cols})"
        )
    defs.extend("    " + clause for clause in constraints.definitions)
    lines.append(",\n".join(defs))
    lines.append(");")
    if use_go:
        lines.append("GO")
    for clause in (*constraints.after_create, *constraints.foreign_keys):
        lines.append(alter_table_add(qualified, clause, use_go=use_go))
    return "\n".join(lines)
