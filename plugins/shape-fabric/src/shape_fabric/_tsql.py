"""T-SQL for the SQL database and Warehouse writers: names, types, DDL, values and connections.

Nothing here builds a statement from a value. Every name is checked and bracket-quoted
(:func:`ident`), every value travels as a driver parameter, and the one thing that cannot be a
parameter (the file location of ``COPY INTO``, a string literal) is validated and escaped in
:mod:`shape_fabric.warehouse`.
"""

from __future__ import annotations

import hashlib
import math
import os
import re
import time
from collections.abc import Mapping, Sequence
from typing import Any

import pyarrow as pa  # type: ignore[import-untyped]
import pyarrow.compute as pc  # type: ignore[import-untyped]
import pyarrow.types as pat  # type: ignore[import-untyped]

from shape.builtins.sinks.sql import _column_type
from shape.errors import ShapeError
from shape.generation.write_constraints import ConstraintDDL

from ._auth import SCOPE_SQL, token_for
from .errors import AuthError, optional_plugin

WAREHOUSE_HOSTS = (".datawarehouse.fabric.microsoft.com",)
MAX_IDENT = 128
ACCESS_TOKEN_ATTR = 1256  # SQL_COPT_SS_ACCESS_TOKEN


def _sql() -> Any:
    """``shape_sqlserver.sql``, the SQL Server plugin's T-SQL helpers. That plugin is the
    ``[sqlserver]`` extra, imported when a SQL target is used: without it this module still
    imports, and a SQL target says what to install."""
    return optional_plugin("shape_sqlserver.sql")


def build_connection_string(*args: Any, **kwargs: Any) -> str:
    """:func:`shape_sqlserver.sql.build_connection_string`."""
    return str(_sql().build_connection_string(*args, **kwargs))


def token_credential(token: Any) -> Any:
    """The SQL plugin's masked credential for a caller-supplied access token."""
    auth = optional_plugin("shape_sqlserver.auth")
    creds = auth.Credentials(method="token", token=token)
    try:
        creds.validate()
    except auth.SqlServerError as exc:
        raise AuthError(str(exc)) from None
    return creds


_SECRET_VALUE = re.compile(
    r"(?i)\b(pwd|password|accesstoken|access token)(\s*=\s*)(\{(?:[^}]|\}\})*\}|[^;\s]+)"
)


def redact(text: str) -> str:
    """``text`` (an error message, a connection string) with passwords and tokens hidden,
    wherever a ``PWD=...`` appears, also inside a longer sentence."""
    from shape.security.redact import redact_text

    return redact_text(_SECRET_VALUE.sub(r"\1\2***", _sql().redact_connection_string(text)))


def ident(name: str) -> str:
    """``name`` as a bracket-quoted identifier; refuses an empty, NUL-containing or over-long
    (more than 128 characters) name."""
    sql = _sql()
    try:
        quoted = sql.quote_ident(name)
    except sql.SqlServerError as exc:
        raise ShapeError(str(exc)) from None
    if len(name) > MAX_IDENT:
        raise ShapeError(f"a SQL name is at most {MAX_IDENT} characters: {name[:40]!r}...")
    return str(quoted)


def qualified(schema: str, table: str) -> str:
    return f"{ident(schema)}.{ident(table)}"


# --- types -------------------------------------------------------------------------------


def _meta_int(meta: Mapping[str, Any], key: str) -> int | None:
    value = meta.get(key)
    if not value:
        return None
    if isinstance(value, bool) or not (
        (isinstance(value, int) and value > 0)
        or (isinstance(value, str) and value.strip().isdigit())
    ):
        raise ShapeError(f"{key} must be a positive whole number, not {value!r}")
    return int(value)


def column_type(
    field: pa.Field,
    meta: Mapping[str, Any] | None = None,
    *,
    warehouse: bool,
    key: bool = False,
    synapse: bool = False,
) -> str:
    """The T-SQL type that holds Arrow ``field``. ``meta`` may give ``max_length``,
    ``precision``, ``scale`` and ``type`` (``"uuid"``). A type SQL cannot hold raises."""
    meta = meta or {}
    t = field.type
    if pat.is_dictionary(t):
        t = t.value_type
    if meta.get("type") == "decimal" and not pat.is_decimal(t):
        try:
            return _column_type(field, meta, "tsql-fabric-warehouse" if warehouse else "tsql")
        except ValueError as exc:
            raise ShapeError(str(exc)) from None
    if pat.is_boolean(t):
        return "BIT"
    if pat.is_integer(t):
        bits = t.bit_width
        if pat.is_signed_integer(t):
            return {8: "SMALLINT", 16: "SMALLINT", 32: "INT", 64: "BIGINT"}[bits]
        return {
            8: "SMALLINT" if warehouse else "TINYINT",
            16: "INT",
            32: "BIGINT",
            64: "DECIMAL(20,0)",
        }[bits]
    if pat.is_floating(t):
        return "FLOAT" if t.bit_width == 64 else "REAL"
    if pat.is_decimal(t):
        if t.precision > 38:
            raise ShapeError(f"column {field.name!r}: SQL decimals hold at most 38 digits")
        if t.scale > t.precision:
            raise ShapeError(
                f"column {field.name!r}: decimal scale {t.scale} exceeds precision {t.precision}"
            )
        if t.scale < 0:
            raise ShapeError(
                f"column {field.name!r}: a SQL decimal cannot have a negative scale ({t}); "
                "cast it to a scale of 0 or more first"
            )
        return f"DECIMAL({t.precision},{t.scale})"
    if pat.is_timestamp(t) or pat.is_time(t):
        return _column_type(field, meta, "tsql-fabric-warehouse" if warehouse else "tsql")
    if pat.is_date(t):
        return "DATE"
    if pat.is_binary(t) or pat.is_large_binary(t) or pat.is_fixed_size_binary(t):
        return "VARBINARY(8000)" if warehouse else "VARBINARY(MAX)"
    if pat.is_string(t) or pat.is_large_string(t):
        if str(meta.get("type")) == "uuid" or any(
            (field.metadata or {}).get(k) == b"uuid" for k in (b"shape.type", b"type")
        ):
            return "VARCHAR(36)" if warehouse else "UNIQUEIDENTIFIER"
        declared = _meta_int(meta, "max_length")
        char = "VARCHAR" if warehouse else "NVARCHAR"
        if declared:
            limit = 8000 if warehouse else 4000  # VARCHAR and NVARCHAR hold at most this
            if declared <= limit:
                return f"{char}({declared})"
            if key:
                raise ShapeError(
                    f"column {field.name!r}: indexed string max_length {declared} exceeds {limit}"
                )
            if warehouse and synapse:
                raise ShapeError(
                    f"column {field.name!r}: a Warehouse string holds at most 8000 characters "
                    f"(max_length {declared})"
                )
            return f"{char}(MAX)"
        if key:
            raise ShapeError(f"column {field.name!r}: indexed string requires explicit max_length")
        return (
            "VARCHAR(8000)"
            if warehouse and synapse
            else ("VARCHAR(MAX)" if warehouse else "NVARCHAR(MAX)")
        )
    raise ShapeError(
        f"column {field.name!r} has type {t}, which a SQL column cannot hold: "
        "convert it (for example to a JSON string) before writing"
    )


STAGE = "#shape_stage"  # the session temporary table an upsert loads each batch into


def identity_parts(meta: Mapping[str, Any]) -> tuple[int, int] | None:
    """``(seed, increment)`` when the column ``meta`` is an identity column, else ``None``. The
    ``identity`` value is ``True`` (1, 1) or ``{"start": int, "step": int}``; both go into DDL text
    so each must be an integer, and the increment cannot be zero."""
    value = meta.get("identity")
    if not value:
        return None
    spec: Mapping[str, Any] = value if isinstance(value, Mapping) else {}
    seed, step = spec.get("start", 1), spec.get("step", 1)
    for what, number in (("start", seed), ("step", step)):
        if isinstance(number, bool) or not isinstance(number, int):
            raise ShapeError(f"identity {what} must be an integer, got {number!r}")
    if step == 0:
        raise ShapeError("identity step cannot be 0")
    return int(seed), int(step)


def create_table_sql(
    schema_name: str,
    table: str,
    schema: pa.Schema,
    *,
    warehouse: bool,
    columns: Mapping[str, Mapping[str, Any]] | None = None,
    primary_key: Sequence[str] = (),
    options: str | None = None,
    constraint_ddl: ConstraintDDL | None = None,
    synapse: bool = False,
    warehouse_identity: bool = False,
) -> str:
    """DDL for ``schema``. Key columns are ``NOT NULL``; a Warehouse key is added by a
    separate ``ALTER TABLE ... NONCLUSTERED ... NOT ENFORCED`` after ``CREATE TABLE``.
    ``options`` is the text of a trailing ``WITH (...)`` clause (a Synapse pool's distribution
    and index); the caller builds it from checked names only."""
    columns = columns or {}
    if len(schema) == 0:
        raise ShapeError(f"table {table!r} has no columns: a SQL table needs at least one column")
    key = list(primary_key)
    unknown = [c for c in key if c not in schema.names]
    if unknown:
        raise ShapeError(f"primary key column {unknown[0]!r} is not a column of {table!r}")
    lines = []
    indexed = set(key) | (constraint_ddl.unique_columns if constraint_ddl else frozenset())
    for field in schema:
        meta = columns.get(field.name, {})
        sql_type = column_type(
            field, meta, warehouse=warehouse, key=field.name in indexed, synapse=synapse
        )
        nullable = bool(meta.get("nullable", field.nullable)) and field.name not in key
        identity = identity_parts(meta) if not warehouse or warehouse_identity else None
        if identity is not None:
            if warehouse:
                if identity != (1, 1):
                    raise ShapeError(
                        "Fabric Warehouse does not support a custom identity seed or increment"
                    )
                if not pat.is_int64(field.type):
                    raise ShapeError("Fabric Warehouse IDENTITY requires a bigint column")
                sql_type = "BIGINT IDENTITY"
            else:
                sql_type = f"BIGINT IDENTITY({identity[0]}, {identity[1]})"
            nullable = False
        default = (
            f" DEFAULT {constraint_ddl.defaults[field.name]}"
            if constraint_ddl and field.name in constraint_ddl.defaults
            else ""
        )
        lines.append(
            f"    {ident(field.name)} {sql_type}{default} {'NULL' if nullable else 'NOT NULL'}"
        )
    if key and not warehouse:
        cols = ", ".join(ident(c) for c in key)
        name = ident(_key_name(table))
        lines.append(f"    CONSTRAINT {name} PRIMARY KEY ({cols})")
    if constraint_ddl:
        lines.extend("    " + clause for clause in constraint_ddl.definitions)
    body = ",\n".join(lines)
    # every name went through ident(); there are no values in this statement
    tail = f"\nWITH ({options})" if options else ""
    sql = f"CREATE TABLE {qualified(schema_name, table)} (\n{body}\n){tail}"  # nosec B608
    if key and warehouse:
        # Fabric Warehouse and dedicated Synapse pools require this separate statement.
        # Return one DDL batch, so create_ddl callers also get the declared constraint.
        cols = ", ".join(ident(c) for c in key)
        sql += (
            f";\nALTER TABLE {qualified(schema_name, table)} ADD CONSTRAINT "
            f"{ident(_key_name(table))} PRIMARY KEY NONCLUSTERED ({cols}) NOT ENFORCED"
        )
    return sql


def _key_name(table: str) -> str:
    """``PK_<table>``; when that is longer than a SQL name may be (128), the table name is cut
    and a hash of the whole name keeps two long tables' keys apart."""
    name = "PK_" + table
    if len(name) <= 128:
        return name
    digest = hashlib.sha256(table.encode("utf-8")).hexdigest()[:8]
    return f"PK_{table[:116]}_{digest}"


def drop_table_sql(schema_name: str, table: str, *, if_exists: bool = False) -> str:
    clause = "IF EXISTS " if if_exists else ""
    return f"DROP TABLE {clause}{qualified(schema_name, table)}"  # nosec B608 - quoted names only


def truncate_sql(schema_name: str, table: str) -> str:
    return f"TRUNCATE TABLE {qualified(schema_name, table)}"  # nosec B608 - quoted names only


def delete_sql(schema_name: str, table: str) -> str:
    return f"DELETE FROM {qualified(schema_name, table)}"  # nosec B608 - quoted names only


def identity_insert_sql(schema_name: str, table: str, on: bool) -> str:
    return f"SET IDENTITY_INSERT {qualified(schema_name, table)} {'ON' if on else 'OFF'}"


def nocheck_sql(schema_name: str, table: str) -> str:
    return f"ALTER TABLE {qualified(schema_name, table)} NOCHECK CONSTRAINT ALL"


def check_all_sql(schema_name: str, table: str) -> str:
    """Re-enable every constraint and validate the rows (they become trusted again)."""
    return f"ALTER TABLE {qualified(schema_name, table)} WITH CHECK CHECK CONSTRAINT ALL"


def check_one_sql(schema_name: str, table: str, constraint: str) -> str:
    return (
        f"ALTER TABLE {qualified(schema_name, table)} WITH CHECK CHECK CONSTRAINT "
        f"{ident(constraint)}"
    )


def enable_sql(schema_name: str, table: str) -> str:
    """Re-enable every constraint without validating the rows already there (it never fails on
    data)."""
    return f"ALTER TABLE {qualified(schema_name, table)} CHECK CONSTRAINT ALL"


CONSTRAINT_NAMES_SQL = (
    "SELECT name FROM sys.foreign_keys WHERE parent_object_id = OBJECT_ID(?) "
    "UNION ALL SELECT name FROM sys.check_constraints WHERE parent_object_id = OBJECT_ID(?)"
)
REFERENCED_SQL = "SELECT 1 FROM sys.foreign_keys WHERE referenced_object_id = OBJECT_ID(?)"


def drop_stage_sql() -> str:
    return f"DROP TABLE IF EXISTS {ident(STAGE)}"


def truncate_stage_sql() -> str:
    return f"TRUNCATE TABLE {ident(STAGE)}"


def create_stage_sql(
    schema: pa.Schema, *, columns: Mapping[str, Mapping[str, Any]] | None, key: Sequence[str]
) -> str:
    """The session temporary table an upsert loads a batch into: the target's column types, every
    column nullable, no keys and no identity."""
    columns = columns or {}
    lines = [
        f"    {ident(f.name)} "
        f"{column_type(f, columns.get(f.name, {}), warehouse=False, key=f.name in key)} NULL"
        for f in schema
    ]
    return f"CREATE TABLE {ident(STAGE)} (\n" + ",\n".join(lines) + "\n)"  # nosec B608


def stage_insert_sql(names: Sequence[str]) -> str:
    cols = ", ".join(ident(n) for n in names)
    marks = ", ".join("?" for _ in names)
    return f"INSERT INTO {ident(STAGE)} ({cols}) VALUES ({marks})"  # nosec B608


def merge_sql(
    schema_name: str,
    table: str,
    names: Sequence[str],
    key: Sequence[str],
    updates: Sequence[str],
) -> str:
    """``MERGE`` of the staged rows into ``table`` on ``key``: matched rows get ``updates``, the
    others are inserted with ``names``. ``HOLDLOCK`` makes the match-and-insert atomic."""
    on = " AND ".join(f"t.{ident(k)} = s.{ident(k)}" for k in key)
    assignments = ", ".join(f"t.{ident(c)} = s.{ident(c)}" for c in updates)
    matched = f" WHEN MATCHED THEN UPDATE SET {assignments}" if updates else ""  # nosec B608
    cols = ", ".join(ident(n) for n in names)
    values = ", ".join(f"s.{ident(n)}" for n in names)
    # every name went through ident(); the rows are in the staging table, not in the statement
    return (  # nosec B608
        f"MERGE {qualified(schema_name, table)} WITH (HOLDLOCK) AS t "
        f"USING {ident(STAGE)} AS s ON {on}{matched} "
        f"WHEN NOT MATCHED THEN INSERT ({cols}) VALUES ({values});"
    )


def count_sql(schema_name: str, table: str) -> str:
    return f"SELECT COUNT(*) FROM {qualified(schema_name, table)}"  # nosec B608 - quoted names only


def create_schema_sql(schema_name: str) -> str:
    """``CREATE SCHEMA`` must be alone in its batch, hence ``EXEC``; the name is quoted and its
    quotes doubled for the string literal."""
    quoted = ident(schema_name).replace("'", "''")
    return (
        "IF NOT EXISTS (SELECT 1 FROM sys.schemas WHERE name = ?) "
        f"EXEC('CREATE SCHEMA {quoted}')"  # nosec B608 - quoted name only
    )


def insert_sql(schema_name: str, table: str, names: Sequence[str]) -> str:
    cols = ", ".join(ident(n) for n in names)
    marks = ", ".join("?" for _ in names)
    # names are quoted by ident(); the values are the driver's parameters
    return f"INSERT INTO {qualified(schema_name, table)} ({cols}) VALUES ({marks})"  # nosec B608


# --- values ------------------------------------------------------------------------------


def normalize_batch(batch: pa.RecordBatch, *, warehouse: bool = True) -> pa.RecordBatch:
    """``batch`` with the types the writers send: dictionaries decoded, nanosecond timestamps
    cut to microseconds (the Warehouse refuses ``timestamp(ns)``) and time zones converted to
    UTC, non-finite floats made NULL."""
    arrays = []
    for col in batch.columns:
        t = col.type
        if pat.is_dictionary(t):
            col = col.cast(t.value_type)
            t = col.type
        if pat.is_uint64(t):
            # ODBC otherwise binds Python ints as signed BIGINT and overflows at 2**63.
            col = col.cast(pa.decimal128(20, 0))
        elif pat.is_timestamp(t):
            if t.tz is not None:
                col = col.cast(pa.timestamp(t.unit, "UTC"))
            col = col.cast(
                pa.timestamp("us", "UTC" if t.tz is not None and not warehouse else None),
                safe=False,
            )
        elif pat.is_time(t) and t.unit == "ns":
            col = col.cast(pa.time64("us"), safe=False)
        elif pat.is_floating(t):
            col = pc.if_else(pc.is_finite(col), col, pa.scalar(None, t))
        arrays.append(col)
    return pa.RecordBatch.from_arrays(arrays, names=batch.schema.names)


def normalize_schema(schema: pa.Schema) -> pa.Schema:
    """The schema :func:`normalize_batch` produces for ``schema``."""
    empty = pa.RecordBatch.from_arrays(
        [pa.array([], type=f.type) for f in schema], names=schema.names
    )
    return normalize_batch(empty).schema


def check_columns(expected: pa.Schema, batch: pa.RecordBatch, table: str) -> None:
    """Every batch of a table must have the first batch's columns, in the same order: the
    ``INSERT`` names them once, so a reordered batch would put values into the wrong columns."""
    if batch.schema.names != expected.names:
        raise ShapeError(
            f"table {table!r}: a batch has columns {batch.schema.names}, "
            f"but the table has {expected.names}"
        )


def widest_first(batch: pa.RecordBatch) -> bool:
    """Whether row 0 holds the longest string (or bytes) of every text column. The ODBC driver
    sizes its parameter buffers from the first row, so when this is false the batch must not
    use ``fast_executemany``, or longer values would be cut."""
    if batch.num_rows < 2:
        return True
    for col in batch.columns:
        t = col.type
        if pat.is_string(t) or pat.is_large_string(t):
            lengths = pc.utf8_length(col)
        elif pat.is_binary(t) or pat.is_large_binary(t):
            lengths = pc.binary_length(col)
        else:
            continue
        top = pc.max(lengths).as_py()
        first = lengths[0].as_py()
        if top is not None and (first or 0) < top:
            return False
    return True


def text_input_sizes(batch: pa.RecordBatch) -> list[Any] | None:
    """``pyodbc`` ``setinputsizes`` entries sized from the whole batch (text and binary columns at
    their longest value, ``None`` for the rest), or ``None`` where pyodbc is not importable.

    With the sizes set, ``fast_executemany`` is safe whatever row comes first: the driver no
    longer sizes its buffers from row 0, so a longer value later in the batch is not cut."""
    try:
        import pyodbc  # type: ignore[import-not-found,unused-ignore]
    except ImportError:
        return None
    sizes: list[Any] = []
    for col in batch.columns:
        t = col.type
        if pat.is_string(t) or pat.is_large_string(t):
            top = pc.max(pc.utf8_length(col)).as_py() or 0
            sizes.append((pyodbc.SQL_WVARCHAR, 0 if top > 4000 else max(top, 1), 0))
        elif pat.is_binary(t) or pat.is_large_binary(t):
            top = pc.max(pc.binary_length(col)).as_py() or 0
            sizes.append((pyodbc.SQL_VARBINARY, 0 if top > 8000 else max(top, 1), 0))
        else:
            sizes.append(None)
    return sizes


def use_fast_executemany(cursor: Any, batch: pa.RecordBatch) -> None:
    """Turn on ``fast_executemany`` for ``batch`` where it is safe: always when the text sizes can
    be set explicitly, else only when row 0 holds the longest value of every text column. (Before
    this, a batch whose first row was not the longest fell back to one round trip per row.)"""
    if not hasattr(cursor, "fast_executemany"):
        return
    sizes = text_input_sizes(batch) if hasattr(cursor, "setinputsizes") else None
    if sizes is not None:
        cursor.setinputsizes(sizes)
        cursor.fast_executemany = True
    else:
        cursor.fast_executemany = widest_first(batch)


def rows_as_params(batch: pa.RecordBatch) -> list[tuple[Any, ...]]:
    """The rows of a normalized ``batch`` as parameter tuples of Python natives."""
    # ODBC TIME_STRUCT has no fractional seconds. ISO text bound as a parameter
    # lets the destination TIME(p) retain microseconds instead of silently dropping them.
    columns = [
        [None if value is None else value.isoformat() for value in c.to_pylist()]
        if pat.is_time(c.type)
        else c.to_pylist()
        for c in batch.columns
    ]
    rows = list(zip(*columns, strict=True)) if columns else []
    return [
        tuple(None if isinstance(v, float) and math.isnan(v) else v for v in row) for row in rows
    ]


# --- connections -------------------------------------------------------------------------


def normalize_connection_string(
    cs: str, driver: str | None = None, *, credential: Any = None
) -> str:
    """:func:`shape_sqlserver.sql.normalize_connection_string` (the Fabric portal's ADO.NET string
    as an ODBC one), with its refusals as :class:`ShapeError`."""
    sql = _sql()
    try:
        if credential is not None:
            auth = optional_plugin("shape_sqlserver.auth")
            if isinstance(credential, auth.Credentials) and credential.method == "token":
                auth.validate_token_connection_string(cs)
        return str(sql.normalize_connection_string(cs, driver))
    except sql.SqlServerError as exc:
        raise ShapeError(str(exc)) from None


def is_warehouse(connection_string: str | None) -> bool:
    return bool(connection_string) and any(
        h in str(connection_string).lower() for h in WAREHOUSE_HOSTS
    )


QUERY_TIMEOUT_SECONDS = 900


def _bounded(conn: Any, query_timeout: int | None) -> Any:
    """Give every statement on ``conn`` a deadline (pyodbc's default is none)."""
    seconds = query_timeout
    if seconds is None:
        raw = os.environ.get("SHAPE_SQL_QUERY_TIMEOUT", "")
        seconds = int(raw) if raw.strip().isdigit() else QUERY_TIMEOUT_SECONDS
    try:
        conn.timeout = seconds
    except AttributeError:  # not a pyodbc connection (a test double): nothing to bound
        pass
    return conn


_LOGIN_KEYS = re.compile(r"(^|;)\s*(uid|pwd|user id|password|authentication)\s*=", re.IGNORECASE)


def connect(
    connection_string: str,
    credential: Any = None,
    *,
    timeout: int = 120,
    query_timeout: int | None = None,
    retries: int = 3,
    retry_delay: float = 2.0,
) -> Any:
    """An open pyodbc connection (``autocommit`` off).

    Without ``credential`` the connection string carries the login (SQL login, or an ODBC
    ``Authentication=`` mode). With a ``credential`` its token for Azure SQL / Fabric is passed
    to the driver, and the connection string must not hold a login. Token sign-in is retried (a
    managed identity endpoint can be slow to answer right after a notebook starts).

    ``timeout`` bounds the login; ``query_timeout`` (default :data:`QUERY_TIMEOUT_SECONDS`, or
    ``SHAPE_SQL_QUERY_TIMEOUT``) bounds every statement, so a stalled load fails with the driver's
    timeout message instead of waiting forever.
    """
    # Direct connections (including publish setup/cleanup) need the same portal-string
    # normalization as SqlConnection. Already normalized ODBC strings stay unchanged.
    connection_string = normalize_connection_string(connection_string, credential=credential)
    try:
        import pyodbc  # type: ignore[import-not-found,unused-ignore]
    except ImportError as exc:
        raise ShapeError(
            "pyodbc is not available. Install it and the Microsoft ODBC Driver 18 for SQL Server "
            "(on Linux also unixODBC)."
        ) from exc
    if credential is None:
        problem = None
        try:
            conn = pyodbc.connect(connection_string, autocommit=False, timeout=timeout)
        except pyodbc.Error as exc:
            problem = _sql().redact_login_error(str(exc), connection_string)
        if problem is not None:
            raise ShapeError(f"could not connect: {redact(problem)}")
        return _bounded(conn, query_timeout)
    auth = optional_plugin("shape_sqlserver.auth")
    if isinstance(credential, auth.Credentials) and credential.method == "token":
        try:
            conn = auth.connect_with_access_token(
                pyodbc, connection_string, credential, timeout=timeout, autocommit=False
            )
        except auth.SqlServerError as exc:
            raise AuthError(str(exc)) from None
        return _bounded(conn, query_timeout)
    if _LOGIN_KEYS.search(connection_string):
        raise ShapeError(
            "a connection string used with a credential must not hold UID, PWD or Authentication"
        )
    last = ""
    for attempt in range(1, max(retries, 1) + 1):
        bearer = token_for(credential, SCOPE_SQL)
        token = bearer.encode("utf-16-le")
        packed = len(token).to_bytes(4, "little") + token
        try:
            return _bounded(
                pyodbc.connect(
                    connection_string,
                    attrs_before={ACCESS_TOKEN_ATTR: packed},
                    autocommit=False,
                    timeout=timeout,
                ),
                query_timeout,
            )
        except pyodbc.Error as exc:
            last = _sql().redact_login_error(str(exc), connection_string, bearer)
            if attempt < retries:
                time.sleep(retry_delay * attempt)
    raise ShapeError(f"could not connect: {redact(last)}")
