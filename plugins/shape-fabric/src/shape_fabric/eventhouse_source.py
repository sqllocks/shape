"""Fabric Eventhouse catalog metadata and paged KQL table reads."""

from __future__ import annotations

import json
import re
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any
from urllib.parse import parse_qs, unquote, urlsplit

import pyarrow as pa  # type: ignore[import-untyped]

from shape.errors import ShapeError

from .eventhouse import token_source
from .kusto import (
    KustoClient,
    KustoTarget,
    Transport,
    catalog_field,
    check_name,
    dedupe_query,
    field_kusto_type,
    q,
    show_table_schema_command,
)

SHAPE_API = "1.0"
_INTERNAL = {"_shape_table", "_shape_seq"}


@dataclass(frozen=True)
class EventhouseTable:
    name: str
    schema: pa.Schema
    catalog_rows: int | None
    docstring: str | None
    folder: str | None


@dataclass(frozen=True)
class EventhouseCatalog:
    database: str
    tables: tuple[EventhouseTable, ...]


def _records(table: dict[str, Any], required: str = "") -> list[dict[str, Any]]:
    try:
        names = [column["ColumnName"] for column in table["Columns"]]
        if (
            any(not isinstance(name, str) for name in names)
            or len(set(names)) != len(names)
            or (required and required not in names)
        ):
            raise ValueError
        return [dict(zip(names, row, strict=True)) for row in table["Rows"]]
    except (KeyError, TypeError, ValueError):
        raise ShapeError("eventhouse metadata response is malformed") from None


def _property(metadata: dict[str, Any], name: str) -> str | None:
    value = metadata.get(name)
    if value is not None and not isinstance(value, str):
        raise ShapeError("eventhouse table properties are malformed")
    return value


def parse(uri: str) -> tuple[KustoTarget, str | None, bool]:
    try:
        parts = urlsplit(uri)
        query = parse_qs(parts.query, keep_blank_values=True)
        if (
            parts.scheme != "eventhouse"
            or not parts.hostname
            or parts.username is not None
            or parts.password is not None
            or parts.fragment
            or len(parts.path.strip("/").split("/")) != 1
            or not parts.path.strip("/")
        ):
            raise ValueError
        if set(query) - {"table", "tls", "dedupe"} or any(len(v) != 1 for v in query.values()):
            raise ValueError
        for key in ("tls", "dedupe"):
            if key in query and query[key][0].lower() not in ("true", "false"):
                raise ValueError
        table = query.get("table", [None])[0]
        if parts.port == 0:
            raise ValueError
        database = check_name(unquote(parts.path.strip("/")))
        if table is not None:
            check_name(table)
        return (
            KustoTarget(
                parts.netloc,
                database,
                query.get("tls", ["true"])[0].lower() == "true",
            ),
            table,
            query.get("dedupe", ["false"])[0].lower() == "true",
        )
    except (ValueError, ShapeError):
        raise ShapeError(
            "eventhouse source URI must be eventhouse://<host>/<database>?table=T"
            "[&tls=false][&dedupe=true]; credentials belong in options or the environment"
        ) from None


def _limit(
    options: dict[str, Any], key: str, default: int, low: int, high: int | None = None
) -> int:
    value = options.get(key, default)
    if (
        isinstance(value, bool)
        or not isinstance(value, int)
        or value < low
        or (high is not None and value > high)
    ):
        raise ShapeError(f"{key} must be an integer between {low} and {high or 'unlimited'}")
    return value


def _convert(value: Any, kind: str) -> Any:
    if value is None:
        return None
    if kind == "dynamic":
        if isinstance(value, str):
            try:
                value = json.loads(value)
            except json.JSONDecodeError:
                pass  # a transport may already have decoded a dynamic string scalar
        return json.dumps(value, separators=(",", ":"), ensure_ascii=False)
    if kind == "decimal":
        return Decimal(str(value))
    if kind == "datetime":
        result = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        return result.replace(tzinfo=UTC) if result.tzinfo is None else result.astimezone(UTC)
    if kind == "timespan":
        match = re.fullmatch(r"(-)?(?:(\d+)\.)?(\d{2}):(\d{2}):(\d{2})(?:\.(\d{1,7}))?", str(value))
        if not match:
            raise ValueError("invalid timespan")
        sign, days, hours, minutes, seconds, fraction = match.groups()
        if int(hours) > 23 or int(minutes) > 59 or int(seconds) > 59:
            raise ValueError("invalid timespan")
        nanos = (
            ((int(days or 0) * 24 + int(hours)) * 60 + int(minutes)) * 60 + int(seconds)
        ) * 10**9 + int((fraction or "").ljust(9, "0"))
        return -nanos if sign else nanos
    return value


class _ReadClient(KustoClient):
    """Reject partial results and keep service error bodies out of user errors."""

    def _json_call(self, path: str, csl: str, *, timeout: float | None = None) -> Any:
        try:
            doc = super()._json_call(path, csl, timeout=timeout)
        except (ShapeError, ConnectionError):
            raise ShapeError("eventhouse read request failed or table not found") from None
        if not isinstance(doc, dict) or doc.get("error") or doc.get("Exceptions"):
            raise ShapeError("eventhouse read failed; no partial result is used")
        tables = doc.get("Tables")
        if (
            not isinstance(tables, list)
            or not tables
            or any(
                not isinstance(table, dict)
                or not isinstance(table.get("Rows"), list)
                or any(not isinstance(row, list) for row in table["Rows"])
                for table in tables
            )
        ):
            raise ShapeError("eventhouse read response is malformed")
        for table in tables:
            if table.get("TableKind") == "QueryCompletionInformation" and any(
                "error" in str(row).lower() for row in table["Rows"]
            ):
                raise ShapeError("eventhouse read failed; no partial result is used")
            if table.get("TableName") != "QueryStatus":
                continue
            for status in _records(table, "StatusCode"):
                if status.get("StatusCode") not in (None, 0, "0") or str(
                    status.get("SeverityName", "")
                ).lower() in ("error", "fatal", "critical"):
                    raise ShapeError(
                        "eventhouse query was truncated or failed; no partial result is used; "
                        "reduce batch_size for the 64 MB result limit"
                    )
        return doc


class EventhouseSource:
    name = "eventhouse"
    schemes = ("eventhouse",)

    def __init__(self, transport: Transport | None = None):
        self._transport = transport

    def can_open(self, uri: str) -> bool:
        return uri.startswith("eventhouse://")

    def _client(self, uri: str, options: dict[str, Any]) -> tuple[KustoClient, str | None, bool]:
        target, table, dedupe = parse(uri)
        return (
            _ReadClient(
                target,
                token_source(target, options.get("token"), options.get("credential")),
                transport=self._transport,
            ),
            table,
            dedupe,
        )

    def _schema(self, client: KustoClient, table: str) -> pa.Schema:
        doc = client.mgmt(show_table_schema_command(table))
        try:
            (record,) = _records(doc["Tables"][0], "Schema")
            cols = json.loads(record["Schema"])["OrderedColumns"]
            if not isinstance(cols, list) or not cols:
                raise ValueError
            names = [column["Name"] for column in cols]
            for name in names:
                check_name(name)
            kinds = [column["CslType"].lower() for column in cols]
            if len(set(names)) != len(names):
                raise ValueError
        except (AttributeError, KeyError, TypeError, ValueError, ShapeError):
            raise ShapeError("eventhouse table schema is missing or malformed") from None
        return pa.schema(
            [catalog_field(name, kind) for name, kind in zip(names, kinds, strict=True)]
        )

    def _catalog(self, client: KustoClient, table: str | None) -> EventhouseCatalog:
        entries: dict[str, dict[str, Any]] = {}
        if table is not None:
            entries[table] = {}
        else:
            doc = client.mgmt(".show tables")
            for record in _records(doc["Tables"][0], "TableName"):
                name = record["TableName"]
                try:
                    check_name(name)
                except ShapeError:
                    raise ShapeError("eventhouse catalog contains an invalid table name") from None
                if name in entries:
                    raise ShapeError("eventhouse catalog contains duplicate table names")
                entries[name] = record

        tables = []
        for name, record in sorted(entries.items()):
            schema = self._schema(client, name)
            doc = client.mgmt(f".show table {q(name)} details")
            details = _records(doc["Tables"][0])
            if len(details) > 1:
                raise ShapeError("eventhouse table details are malformed")
            info = details[0] if details else {}
            count = info.get("TotalRowCount", info.get("RowCount"))
            if count is not None and (type(count) is not int or count < 0):
                raise ShapeError("eventhouse catalog row count is malformed")
            properties = {**info, **record}
            tables.append(
                EventhouseTable(
                    name,
                    schema,
                    count,
                    _property(properties, "DocString"),
                    _property(properties, "Folder"),
                )
            )
        return EventhouseCatalog(client.target.database, tuple(tables))

    def read_catalog(self, uri: str, **options: Any) -> EventhouseCatalog:
        """Read declared schemas and table metadata without querying table rows."""
        client, table, _ = self._client(uri, options)
        return self._catalog(client, table)

    def schema(self, uri: str, **options: Any) -> pa.Schema:
        client, table, _ = self._client(uri, options)
        if table is None:
            raise ShapeError(
                "eventhouse schema needs table=; profiling without table reads every table"
            )
        return self._schema(client, table)

    def _read(
        self,
        client: KustoClient,
        table: str,
        dedupe: bool,
        options: dict[str, Any],
        schema: pa.Schema | None = None,
    ) -> Iterator[pa.RecordBatch]:
        size = _limit(options, "batch_size", 65536, 1, 500000)
        sample = _limit(options, "sample_rows", 1000, 0)
        if schema is None:
            schema = self._schema(client, table)
        kinds = [field_kusto_type(field) for field in schema]
        base = dedupe_query(table) if dedupe and _INTERNAL <= set(schema.names) else q(table)
        if dedupe and _INTERNAL <= set(schema.names):
            base += " | project " + ", ".join(q(n) for n in schema.names)
        if {"__shape_read_row", "__shape_read_order"} & set(schema.names):
            raise ShapeError("eventhouse source reserves __shape_read_row and __shape_read_order")
        if sample:
            base += f" | sample {sample}"
            # Materialize the sample once so paging cannot independently resample each page.
            size = min(size, sample)
        offset = 0
        # Sampling is fetched once (up to the service row cap), then split into batches.
        if sample:
            if sample > 500000:
                raise ShapeError(
                    "sample_rows exceeds the 500000-row query cap; use sample_rows=0 for paging"
                )
            rows = client.query(base)
            for start in range(0, len(rows), size):
                yield self._batch(rows[start : start + size], schema, kinds)
            return
        order = "tostring(pack_array(" + ", ".join(q(n) for n in schema.names) + "))"
        while True:
            rows = client.query(
                f"{base} | extend __shape_read_order = {order} "
                f"| sort by ingestion_time() asc, __shape_read_order asc | serialize "
                f"| extend __shape_read_row = row_number() "
                f"| where __shape_read_row > {offset} "
                f"and __shape_read_row <= {offset + size} "
                "| project-away __shape_read_row, __shape_read_order"
            )
            if len(rows) > size:
                raise ShapeError("eventhouse query returned more rows than the requested page")
            if not rows:
                return
            yield self._batch(rows, schema, kinds)
            offset += len(rows)
            if len(rows) < size:
                return

    def _batch(self, rows: list[list[Any]], schema: pa.Schema, kinds: list[str]) -> pa.RecordBatch:
        try:
            if any(len(row) != len(schema) for row in rows):
                raise ValueError
            return pa.RecordBatch.from_arrays(
                [
                    pa.array([_convert(row[i], kind) for row in rows], type=schema[i].type)
                    for i, kind in enumerate(kinds)
                ],
                schema=schema,
            )
        except (ValueError, TypeError, OverflowError, pa.ArrowException):
            raise ShapeError(
                "eventhouse returned a value incompatible with its declared schema"
            ) from None

    def read(self, uri: str, **options: Any) -> Iterator[pa.RecordBatch]:
        client, table, dedupe = self._client(uri, options)
        if table is None:
            raise ShapeError("eventhouse read needs table=")
        return self._read(client, table, dedupe, options)

    def profile_tables(
        self, uri: str, **options: Any
    ) -> tuple[dict[str, pa.Table], dict[str, dict[str, Any]]]:
        client, table, dedupe = self._client(uri, options)
        catalog = self._catalog(client, table)
        if not catalog.tables:
            raise ShapeError("eventhouse database has no tables")
        tables, metadata = {}, {}
        for record in catalog.tables:
            data = pa.Table.from_batches(
                self._read(client, record.name, dedupe, options, record.schema),
                schema=record.schema,
            )
            metadata[record.name] = {
                "sampled_rows": data.num_rows,
                "sample_method": "sample" if options.get("sample_rows", 1000) else "none",
                "catalog_rows": record.catalog_rows,
            }
            tables[record.name] = data.drop([n for n in data.column_names if n in _INTERNAL])
        return tables, metadata
