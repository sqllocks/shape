"""``mssql://`` source: one SQL Server table as a stream of Arrow record batches.

URI: ``mssql://SERVER[:PORT]/DATABASE?schema=dbo&table=orders``. The URI never carries a
secret. Options (all optional):

``connection``
    an open DB-API connection; reused and left open. With it the URI may be just
    ``mssql:///?table=orders``.
``connection_string``
    a full ODBC connection string, instead of building one from the URI.
``credentials`` / ``auth``
    a :class:`~shape_sqlserver.auth.Credentials`, or one of its method names (default ``cli``).
``token``
    with ``auth="token"``, a bearer supplied in memory or an ``env://NAME`` reference.
``user`` and ``password``
    a SQL login, used with ``auth="sql"`` (or when given, by default).
``batch_size``
    rows per record batch (default 65536).
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from typing import Any
from urllib.parse import parse_qs, parse_qsl, unquote, urlparse

import pyarrow as pa  # type: ignore[import-untyped]

from .auth import Credentials, connect
from .catalog import Catalog, TableInfo, read_catalog
from .profiler import profile_database
from .sql import (
    DEFAULT_SAMPLE_ROWS,
    DEFAULT_SCHEMA,
    SqlServerError,
    build_connection_string,
    datetimeoffset_from_bytes,
    qualified_name,
    quote_ident,
    register_converters,
)

SCHEME = "mssql"
DEFAULT_BATCH_SIZE = 65536
_KEY_ENFORCEMENT = {
    "sql-server": "enforced",
    "azure-sql-database": "enforced",
    "fabric-sql-database": "enforced",
    "fabric-warehouse": "declared_not_enforced",
}


def _parse_scope(uri: str) -> tuple[str, int | None, str | None, str, str | None]:
    try:
        parsed = urlparse(uri)
        port = parsed.port
    except ValueError:
        raise SqlServerError("invalid mssql:// server or port") from None
    if any(key.lower() == "token" for key, _ in parse_qsl(parsed.query, keep_blank_values=True)):
        raise SqlServerError("pass the token in source options")
    if parsed.username is not None or any(
        key.lower() in {"password", "pwd", "client_secret"}
        for key, _ in parse_qsl(parsed.query, keep_blank_values=True)
    ):
        raise SqlServerError("pass credentials in source options")
    if parsed.scheme != SCHEME:
        raise SqlServerError("the source is not an mssql:// URI")
    query = parse_qs(parsed.query, keep_blank_values=True)
    tables = query.get("table", [])
    if "table" in query and (len(tables) != 1 or not tables[0]):
        raise SqlServerError("specify one non-empty table name or omit table=")
    schema = query.get("schema", [DEFAULT_SCHEMA])[0] or DEFAULT_SCHEMA
    database = unquote(parsed.path.lstrip("/")) or None
    return parsed.hostname or "", port, database, schema, tables[0] if tables else None


def parse_uri(uri: str) -> tuple[str, int | None, str | None, str, str]:
    """``(server, port, database, schema, table)`` of an ``mssql://`` table URI."""
    server, port, database, schema, table = _parse_scope(uri)
    if table is None:
        raise SqlServerError("the URI names no table; add ?table=NAME (and schema=NAME)")
    return server, port, database, schema, table


def normalize_value(value: Any, type_name: str) -> Any:
    """A driver value as Arrow expects it (``datetimeoffset`` arrives as raw bytes)."""
    if value is None:
        return None
    if type_name == "datetimeoffset" and isinstance(value, bytes | bytearray):
        return datetimeoffset_from_bytes(value)
    if isinstance(value, dt.datetime) and value.tzinfo is not None:
        return value.astimezone(dt.UTC)
    if type_name == "uniqueidentifier":
        return str(value)
    if type_name in ("binary", "varbinary", "image", "rowversion", "timestamp"):
        return bytes(value)
    return value


class SqlServerSource:
    """Reads a SQL Server table (``mssql://`` URI) as record batches."""

    name = "mssql"
    schemes = (SCHEME,)

    def __init__(self, connection_factory: Callable[[], Any] | None = None) -> None:
        # Opens the connection when neither ``connection`` nor ``connection_string`` is given
        # (tests, and hosts that manage their own connections).
        self._factory = connection_factory

    def can_open(self, uri: str) -> bool:
        parsed = urlparse(uri)
        return parsed.scheme == SCHEME and bool(parse_qs(parsed.query).get("table"))

    def _credentials(self, options: dict[str, Any]) -> Credentials:
        given = options.get("credentials")
        if "token" in options:
            if isinstance(given, Credentials) or options.get("auth") not in (None, "token"):
                raise SqlServerError(
                    "use the token option without credentials or another auth method"
                )
            return Credentials(method="token", token=options["token"])
        if isinstance(given, Credentials):
            return given
        auth = options.get("auth") or ("sql" if options.get("user") else "cli")
        return Credentials(
            method=str(auth),
            tenant_id=options.get("tenant_id"),
            client_id=options.get("client_id"),
            client_secret=options.get("client_secret"),
        )

    def _open(self, uri: str, options: dict[str, Any]) -> tuple[Any, bool]:
        """``(connection, owned)``."""
        creds = self._credentials(options)
        platform = options.get("platform")
        if platform is not None and (
            not isinstance(platform, str) or platform not in _KEY_ENFORCEMENT
        ):
            raise SqlServerError("choose a supported T-SQL platform ID")
        if platform in ("fabric-warehouse", "fabric-sql-database") and creds.method == "sql":
            raise SqlServerError(
                "use Microsoft Entra authentication for the selected Fabric endpoint"
            )
        if options.get("connection") is not None:
            if creds.method == "token":
                raise SqlServerError("use either a token or an open connection")
            register_converters(options["connection"])
            return options["connection"], False
        text = options.get("connection_string")
        if not text and self._factory is not None:
            if creds.method == "token":
                raise SqlServerError("use either a token or a connection factory")
            return self._factory(), True
        if not text:
            server, port, database, _, _ = _parse_scope(uri)
            if not server:
                raise SqlServerError(
                    "the URI names no server; use mssql://SERVER/DATABASE?table=NAME or pass "
                    "connection_string= or connection="
                )
            text = build_connection_string(
                f"{server},{port}" if port else server,
                database,
                user=options.get("user"),
                password=options.get("password"),
                trust_server_certificate=bool(options.get("trust_server_certificate", False)),
            )
        return connect(text, creds), True

    @contextmanager
    def _connection(self, uri: str, options: dict[str, Any]) -> Iterator[Any]:
        conn, owned = self._open(uri, options)
        try:
            yield conn
        finally:
            if owned:
                conn.close()

    def read_catalog(self, uri: str, **options: Any) -> Catalog:
        """Browse declared table schemas and keys using the shared catalog views."""
        _, _, _, schema_name, table = _parse_scope(uri)
        with self._connection(uri, options) as conn:
            cursor = conn.cursor()
            try:
                catalog = read_catalog(cursor, schema_name, [table] if table else None)
            finally:
                cursor.close()
        if table is not None:
            if not catalog.tables:
                raise SqlServerError(f"table {schema_name}.{table} not found")
            catalog.foreign_keys = {
                name: key for name, key in catalog.foreign_keys.items() if key.child_table == table
            }
        catalog.key_enforcement = _KEY_ENFORCEMENT.get(options.get("platform"))
        return catalog

    def profile_source(self, uri: str, **options: Any) -> Any:
        """Profile a schema or selected table with a bounded sample per table."""
        _, _, _, schema_name, table = _parse_scope(uri)
        with self._connection(uri, options) as conn:
            return profile_database(
                connection=conn,
                schema=schema_name,
                tables=[table] if table else None,
                sample_rows=options.get("sample_rows", DEFAULT_SAMPLE_ROWS),
            )

    def schema(self, uri: str, **options: Any) -> pa.Schema:
        _, _, _, schema_name, table = parse_uri(uri)
        with self._connection(uri, options) as conn:
            cursor = conn.cursor()
            try:
                return _table_info(cursor, schema_name, table).arrow_schema
            finally:
                cursor.close()

    def read(self, uri: str, **options: Any) -> Iterator[pa.RecordBatch]:
        _, _, _, schema_name, table = parse_uri(uri)
        batch_size = int(options.get("batch_size", DEFAULT_BATCH_SIZE))
        if batch_size < 1:
            raise SqlServerError("batch_size must be a positive integer")
        with self._connection(uri, options) as conn:
            cursor = conn.cursor()
            try:
                info = _table_info(cursor, schema_name, table)
                schema = info.arrow_schema
                declared = info.primary_key  # the catalog's declared key, in key order
                sql = "SELECT " + ", ".join(quote_ident(c.name) for c in info.columns)
                sql += " FROM " + qualified_name(schema_name, table)
                if declared:
                    sql += " ORDER BY " + ", ".join(quote_ident(c) for c in declared)
                cursor.execute(sql)
                types = [c.type_name for c in info.columns]
                while True:
                    rows = cursor.fetchmany(batch_size)
                    if not rows:
                        break
                    columns = [
                        pa.array(
                            [normalize_value(row[i], types[i]) for row in rows],
                            type=schema.field(i).type,
                        )
                        for i in range(len(types))
                    ]
                    yield pa.RecordBatch.from_arrays(columns, schema=schema)
            finally:
                cursor.close()


def _table_info(cursor: Any, schema_name: str, table: str) -> TableInfo:
    found = read_catalog(cursor, schema_name, [table]).tables
    if not found:
        raise SqlServerError(f"table {schema_name}.{table} not found")
    return found[0]
