"""SQL INSERT sink: one ``<table>.sql`` script per table, with optional DDL.

Dialects: ``tsql``, ``tsql-fabric-warehouse``, ``postgres`` and ``mysql``. The script is a pure
function of the data and the options (no timestamp), so the same input gives the same bytes.

**Identity columns.** A column whose ``columns`` entry has ``identity`` (``{"start", "step"}``, as
``shape.generation.output.sql_options`` writes it for a generation-schema column with
``"identity": true``) is created as ``BIGINT IDENTITY(start, step)`` by the ``tsql`` dialect, and
its ``INSERT`` statements are wrapped in ``SET IDENTITY_INSERT [schema].[table] ON`` / ``OFF`` so
the generated keys that child foreign keys reference are kept. ``tsql-fabric-warehouse`` (no
identity semantics there) and the other dialects ignore ``identity`` and say so in a ``-- NOTE:``
comment and a log warning. Without ``identity`` the script is byte-for-byte what it always was.

Options: ``sql_dialect``, ``schema_name``, ``batch_size``, ``ddl`` / ``drop`` / ``go`` (the
``--sql-ddl``, ``--sql-drop`` and ``--sql-go`` switches), ``columns`` (per column
``{type, nullable, max_length, precision, scale}`` from the generation schema), ``primary_key``
(a list of column names) and ``header`` (extra ``-- `` comment lines).
"""

from __future__ import annotations

import datetime as dt
import logging
import math
import re
from collections.abc import Iterable, Mapping
from decimal import Decimal
from pathlib import Path
from typing import Any

import pyarrow as pa  # type: ignore[import-untyped]
import pyarrow.types as pat  # type: ignore[import-untyped]

import shape
from shape.builtins.sources.files import output_path
from shape.generation._ddl import (
    DIALECTS as DIALECTS,
)
from shape.generation._ddl import (
    FABRIC_WAREHOUSE,
    NO_CONSTRAINTS,
    base_dialect,
    qualified_name,
    quote_identifier,
    render_table,
    script_comment,
)

# The database plugins also use the SQL sink's type helpers.
from shape.generation._ddl import _column_type as _column_type
from shape.generation._ddl import _logical_type as _logical_type
from shape.generation.write_constraints import compile_constraints
from shape.io.store import replace_atomically
from shape.plugins.schemes import require_scheme
from shape.security.sqltext import postgres_text, tsql_text

log = logging.getLogger(__name__)

DEFAULT_BATCH_ROWS = 1000
# T-SQL allows at most 1,000 row value expressions in one INSERT ... VALUES.
TSQL_MAX_BATCH_ROWS = 1000

# sqlcmd, SSMS and Azure Data Studio end a batch at a line that starts with GO, also inside a
# string literal or a bracketed name; a line break in a name or a value must not make one.
_GO_LINE = re.compile(r"(?i)(?:^|[\r\n])[ \t\f\v]*go(?:\W|$)")


def _quote(name: str, dialect: str) -> str:
    return quote_identifier(name, dialect, strict=False)


def _literal(value: Any, dialect: str) -> str:
    if value is None:
        return "NULL"
    if isinstance(value, bool):
        if dialect == "postgres":
            return "TRUE" if value else "FALSE"
        return "1" if value else "0"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        return "NULL" if not math.isfinite(value) else repr(value)
    if isinstance(value, Decimal):
        return "NULL" if not value.is_finite() else format(value, "f")
    if isinstance(value, (bytes, bytearray)):
        hexed = bytes(value).hex()
        if dialect == "postgres":
            return postgres_text(f"\\x{hexed}")
        return f"0x{hexed}" if dialect.startswith("tsql") else f"X'{hexed}'"
    if isinstance(value, dt.datetime):
        if value.tzinfo is not None:
            value = value.astimezone(dt.UTC)
            if dialect in ("mysql", "tsql-fabric", "tsql-fabric-warehouse"):
                value = value.replace(tzinfo=None)
        # Drivers and zoned fidelity use microsecond instants; Arrow ns scalars may
        # expose a datetime subclass whose isoformat would otherwise emit nanoseconds.
        value = dt.datetime(
            value.year,
            value.month,
            value.day,
            value.hour,
            value.minute,
            value.second,
            value.microsecond,
            tzinfo=value.tzinfo,
        )
        text = str(value.isoformat(sep=" "))
    else:
        text = str(value) if not isinstance(value, (dt.date, dt.time)) else value.isoformat()
    escaped = text.replace("'", "''")
    if dialect.startswith("tsql") and _GO_LINE.search(text):
        # split at every line break (NCHAR(10), CHAR(13), ...), so that no line of the script
        # starts with the value's own GO; a long value is cast to (N)VARCHAR(MAX) first
        return tsql_text(escaped, national=dialect == "tsql")
    if dialect == "mysql":
        return "'" + escaped.replace("\\", "\\\\") + "'"
    if dialect == "postgres":
        return postgres_text(escaped)
    # a T-SQL value without a GO line keeps its bytes (#724, INT-20 decision 1)
    return f"N'{escaped}'" if dialect == "tsql" else f"'{escaped}'"


def _primary_key(value: Any) -> list[str]:
    """The ``primary_key`` option as a list of column names (one string is one column)."""
    if not value:
        return []
    names = [value] if isinstance(value, str) else [str(v) for v in value]
    if len(set(names)) != len(names):
        raise ValueError(f"primary_key names a column more than once: {names}")
    return names


class SqlSink:
    """``RecordBatch``es for one table to a ``.sql`` script of ``INSERT`` statements."""

    name = "sql"
    schemes = ("file",)
    extension = "sql"
    # The byte format of the script (docs/GENERATION_STABILITY.md, "Byte-identical files").
    format_version = 2  # 2: PostgreSQL E-literals for a backslash (#285, SEC-high)

    def _target(self, uri: str, table: str) -> Path:
        path = output_path(uri)
        if path.is_dir() or uri.endswith(("/", "\\")):
            path.mkdir(parents=True, exist_ok=True)
            from shape.security.names import contained

            return contained(path, table, ".sql")
        path.parent.mkdir(parents=True, exist_ok=True)
        return path

    def write(self, uri: str, table: str, batches: Iterable[pa.RecordBatch], **options: Any) -> int:
        require_scheme(self, uri)
        dialect = str(options.get("sql_dialect", "tsql"))
        if dialect not in DIALECTS:
            raise ValueError(
                f"unknown SQL dialect {dialect!r}; choose one of {', '.join(DIALECTS)}"
            )
        fabric = dialect == FABRIC_WAREHOUSE
        base = base_dialect(dialect)
        # Fabric Warehouse is T-SQL: GO separators and the 1,000-row limit apply to it too.
        tsql = base == "tsql"
        batch_size = int(options.get("batch_size") or DEFAULT_BATCH_ROWS)
        if batch_size < 1:
            raise ValueError("batch_size must be at least 1")
        if tsql:
            batch_size = min(batch_size, TSQL_MAX_BATCH_ROWS)
        use_go = bool(options.get("go", True)) and tsql
        schema_name = options.get("schema_name")
        meta: Mapping[str, Mapping[str, Any]] = options.get("columns") or {}
        key = _primary_key(options.get("primary_key"))
        target = self._target(uri, table)

        def q(name: str) -> str:
            return _quote(name, base)

        qualified = qualified_name(table, schema_name, base, strict=False)
        literal_dialect = "tsql-fabric" if fabric else base
        identity = [name for name, info in meta.items() if info.get("identity")]
        keep_identity = bool(identity) and tsql and not fabric
        rows = 0
        identity_on = False
        with (
            replace_atomically(target) as temp,
            temp.open("w", encoding="utf-8", newline="\n") as handle,
        ):
            for line in options.get("header") or ():
                handle.write(f"-- {script_comment(line)}\n")
            handle.write(f"-- Generated by Shape v{shape.__version__}\n")
            if identity and not keep_identity:
                what = (
                    "is not supported by Fabric Warehouse"
                    if fabric
                    else "is only used by the tsql dialect"
                )
                note = f"identity {what} and was ignored ({', '.join(identity)})"
                handle.write(f"-- NOTE: {script_comment(note)}\n")
                log.warning("sql sink: %s (table %s)", note, table)
            handle.write("\n")
            handle.write(f"-- {'=' * 60}\n-- Table: {script_comment(table)}\n-- {'=' * 60}\n\n")
            names: list[str] | None = None
            columns = ""
            pending: list[str] = []

            def flush() -> None:
                nonlocal identity_on
                if pending:
                    if keep_identity and not identity_on:
                        handle.write(f"SET IDENTITY_INSERT {qualified} ON;\n")
                        handle.write("GO\n\n" if use_go else "\n")
                        identity_on = True
                    # Script text written to a file, not executed here; every identifier is quoted.
                    handle.write(f"INSERT INTO {qualified} ({columns})\nVALUES\n")  # nosec B608
                    handle.write(",\n".join(pending))
                    handle.write(";\n")
                    handle.write("GO\n\n" if use_go else "\n")
                    pending.clear()

            def start(schema: pa.Schema) -> None:
                nonlocal names, columns
                names = list(schema.names)
                missing = [k for k in key if k not in names]
                if missing:
                    raise ValueError(
                        f"primary_key column(s) {missing} are not columns of table {table!r} "
                        f"(columns: {', '.join(names)})"
                    )
                columns = ", ".join(q(n) for n in names)
                if dialect == "mysql" and any(
                    pat.is_timestamp(f.type) and f.type.tz is not None for f in schema
                ):
                    handle.write("SET time_zone = '+00:00';\n\n")
                if options.get("ddl", True):
                    handle.write(
                        self._ddl(
                            table, qualified, schema, meta, key, base, fabric, options, use_go
                        )
                    )
                    handle.write("\n\n")

            for batch in batches:
                if names is None:
                    start(batch.schema)
                rows += batch.num_rows
                for record in batch.to_pylist():
                    values = ", ".join(_literal(record[n], literal_dialect) for n in names or ())
                    pending.append(f"  ({values})")
                    if len(pending) >= batch_size:
                        flush()
            if names is None:
                start(options.get("schema") or pa.schema([]))
            flush()
            if identity_on:
                handle.write(f"SET IDENTITY_INSERT {qualified} OFF;\n")
                handle.write("GO\n" if use_go else "")
        return rows

    @staticmethod
    def _ddl(
        table: str,
        qualified: str,
        schema: pa.Schema,
        meta: Mapping[str, Mapping[str, Any]],
        key: list[str],
        dialect: str,
        fabric: bool,
        options: Mapping[str, Any],
        use_go: bool,
        *,
        _legacy_design_types: bool = False,
    ) -> str:
        type_dialect = FABRIC_WAREHOUSE if fabric else dialect
        constraints = (
            compile_constraints(
                options,
                columns=schema.names,
                table=table,
                dialect=type_dialect,
                schema_name=options.get("schema_name"),
                table_prefix=options.get("table_prefix") or "",
            )
            if any(k in options for k in ("foreign_keys", "unique", "checks", "defaults"))
            else NO_CONSTRAINTS
        )
        for note in constraints.notes:
            log.warning("%s", note)
        return render_table(
            table,
            qualified,
            schema,
            meta,
            key,
            type_dialect,
            drop=bool(options.get("drop", True)),
            use_go=use_go,
            constraints=constraints,
            legacy_design_types=_legacy_design_types,
        )
