"""``Sink`` adapters over the writers, for code that works with the ``shape.sinks`` Protocol.

Each class has the Protocol's ``write(uri, table, batches, **options) -> int``: one table per call,
the writer built from the URI and the options and closed afterwards. The SQL Server, Warehouse,
Synapse, SQL database, Lakehouse Files and Eventhouse batch sinks are entry points.
Use the writers directly when writing several tables over one connection.

=================  =============================================  =============================
class              URI                                            options
=================  =============================================  =============================
LakehouseSink      folder: path, ``abfss://``, ``onelake://``     format, file_name, directory,
                                                                  schema, credential, filesystem
SqlServerSink      ``mssql://[user@]<host>[:port]/<database>``    the SQL database ones, + user,
                   (or ``sqlserver://``), ``?schema=&write_mode=  password, driver, encrypt,
                   &batch_size=&commit_rows=``                    trust_server_certificate,
                                                                  timeout, commit_rows
SqlDatabaseSink    ``sql-database://<host>/<database>``           connection_string, credential,
                   (or any URI + ``connection_string``)           connection, write_mode,
                                                                  batch_size, schema_name,
                                                                  columns, primary_key, schema
WarehouseSink      ``warehouse://<host>/<database>``              the above, + staging_path,
                                                                  chunk_rows (not batch_size)
SynapseSink        ``synapse://<workspace>.sql.azuresynapse.net/  the above, + staging_path (ADLS
                   <pool>``                                       Gen2, required), chunk_rows,
                                                                  distribution, index,
                                                                  copy_identity, connection_string
EventhouseSink     ``eventhouse://<host>/<database>[/<table>]``   write_mode, kql_table, token,
                                                                  credential, max_request_bytes,
                                                                  schema
EventstreamSink    ``eventstream://<name>[/<entity>]``            connection_string, envelope,
                                                                  partition_key
=================  =============================================  =============================
"""

from __future__ import annotations

import logging
import os
import re
from collections.abc import Callable, Iterable, Iterator, Mapping
from contextlib import ExitStack, contextmanager
from typing import Any
from urllib.parse import SplitResult, parse_qs, parse_qsl, unquote, urlsplit

import pyarrow as pa  # type: ignore[import-untyped]

from shape.errors import ShapeError
from shape.generation._ddl import alter_table_add, script_comment
from shape.plugins.schemes import local_path, uri_scheme
from shape.security.redact import redact_text

from . import _tsql, onelake
from ._storage import Storage
from ._tsql import build_connection_string
from .errors import WriteError
from .eventhouse import ENV_TOKEN, EventhouseTarget, parse_uri
from .eventhouse_writer import EventhouseWriter
from .eventstream_writer import EventstreamWriter
from .kusto import create_table_command
from .kusto import q as kql_identifier
from .lakehouse import LakehouseWriter, _check_format
from .sqldb import (
    SqlDatabaseWriter,
    check_mode,
    constraint_plan,
    plan_write,
    prepare_constraint_tables,
)
from .synapse import SYNAPSE_HOST, SynapseWriter
from .warehouse import WarehouseWriter

log = logging.getLogger(__name__)


def _take(options: dict[str, Any], names: Iterable[str]) -> dict[str, Any]:
    return {k: options.pop(k) for k in tuple(names) if k in options}


def _unknown(sink: str, options: dict[str, Any]) -> None:
    if options:
        raise ShapeError(f"unknown {sink} sink options: {sorted(options)}")


def _supplied_token(opts: dict[str, Any]) -> Any:
    """Consume the supplied token options and leave other auth methods to the caller."""
    method = opts.get("auth")
    use_token = isinstance(method, str) and method.lower() == "token"
    if not use_token and "token" not in opts:
        return None
    if not use_token and method is not None:
        raise ShapeError("the token option requires auth='token'")
    opts.pop("auth", None)
    return _tsql.token_credential(opts.pop("token", None))


def _target_parts(uri: str, scheme: str) -> SplitResult:
    """Validate routing inputs without echoing an untrusted URI."""
    try:
        parts = urlsplit(uri)
        port = parts.port if scheme != "onelake" else None
    except ValueError:
        raise ShapeError(f"invalid {scheme}:// target") from None
    if (
        parts.scheme != scheme
        or not parts.hostname
        or parts.fragment
        or "@" in parts.netloc
        or (port is not None and not port)
        or any(ord(ch) < 32 for ch in uri)
    ):
        raise ShapeError(f"invalid {scheme}:// target; pass credentials separately")
    return parts


@contextmanager
def _redacted_errors(*secrets: Any) -> Iterator[None]:
    """Keep the owning writer's failure type and progress when masking secrets."""
    masked: Exception | None = None
    try:
        yield
    except Exception as exc:
        values = sorted(
            {value for value in secrets if isinstance(value, str) and value}, key=len, reverse=True
        )

        def clean(message: str) -> str:
            for value in values:
                message = message.replace(value, "***")
            return redact_text(message)

        chain: BaseException | None = exc
        seen: set[int] = set()
        while chain is not None and id(chain) not in seen:
            seen.add(id(chain))
            if clean(str(chain)) != str(chain):
                if isinstance(exc, WriteError):
                    masked = type(exc)(clean(str(exc)), exc.result, exc.rows_committed)
                else:
                    masked = ShapeError(clean(str(exc)))
                break
            chain = chain.__cause__ or chain.__context__
        if masked is None:
            raise
    if masked is not None:
        raise masked from None


def connection_string_for(uri: str, options: dict[str, Any], scheme: str) -> str | None:
    """The ``connection_string`` option, else a server and database taken from ``uri``."""
    given = options.pop("connection_string", None)
    if given:
        return str(given)
    if options.get("connection") is not None:
        return None
    parts = urlsplit(uri)
    if "@" in parts.netloc:
        # Never echo the URI here: its user info may hold a password.
        raise ShapeError(
            f"a {scheme}:// URI holds no user or password: sign in with credential= (Microsoft "
            "Entra), or give connection_string"
        )
    try:
        port = parts.port
    except ValueError:
        raise ShapeError(f"the {scheme}:// URI has no usable port") from None
    database = unquote(parts.path.lstrip("/")).split("/")[0]
    if parts.scheme != scheme or not parts.hostname or not database:
        raise ShapeError(
            f"give connection_string, or a URI of the form {scheme}://<host>[:port]/<database>: "
            f"{uri!r}"
        )
    server = f"{parts.hostname},{port}" if port else parts.hostname
    return str(build_connection_string(server, database))


class LakehouseSink:
    name = "lakehouse"
    schemes = ("abfss", "onelake", "file")
    # Direct and scale calls still accept local directories and ABFSS. Generic ABFSS
    # routing keeps its existing landing options and remains owned by the core sink.
    uri_schemes = ("onelake",)
    streaming_error = "the lakehouse sink writes batches; use abfss:// for a OneLake Files stream"

    @staticmethod
    def validate_target(uri: str) -> None:
        path = LakehouseSink._files_path(uri)
        if path.path == "Files":
            raise ShapeError("choose a concrete onelake:// workspace/item/Files/<folder> target")

    @staticmethod
    def _files_path(uri: str) -> onelake.OneLakePath:
        parts = _target_parts(uri, "onelake")
        try:
            if parts.query or "?" in uri or "#" in uri:
                raise ShapeError("query and fragment are not accepted")
            path = onelake.parse(uri)
            for segment in path.path.split("/"):
                if segment:
                    onelake.segment(segment)
        except (ShapeError, ValueError):
            raise ShapeError("invalid onelake:// workspace/item/Files/<folder> target") from None
        if path.section != "Files":
            raise ShapeError(
                "choose a onelake:// workspace/item/Files/<folder> target for files; "
                "for Tables/ use delta+abfss:// and the Delta sink"
            )
        return path

    def _options(self, uri: str, table: str, opts: dict[str, Any]) -> tuple[str, dict[str, Any]]:
        keys = _take(opts, ("file_name", "directory", "schema"))
        directory = keys.get("directory")
        if uri_scheme(uri) == "onelake":
            root = self._files_path(uri)
            if directory:
                try:
                    if uri_scheme(str(directory)) == "onelake":
                        dest = self._files_path(str(directory))
                    else:
                        # Direct callers can supply a long-form path in the same folder.
                        dest = onelake.parse(str(directory))
                        for part in dest.path.split("/"):
                            onelake.segment(part)
                except ShapeError:
                    raise ShapeError(
                        "directory must stay within the OneLake Files target"
                    ) from None
                prefix = root.path.rstrip("/") + "/"
                if (root.workspace, root.item) != (dest.workspace, dest.item) or (
                    dest.path != root.path and not dest.path.startswith(prefix)
                ):
                    raise ShapeError("directory must stay within the OneLake Files target")
                keys["directory"] = dest.abfss()
            uri = root.abfss()
        elif uri_scheme(uri) == "file":
            uri = str(local_path(uri))
        onelake.join(uri, table)
        if file_name := keys.get("file_name"):
            onelake.segment(file_name, "file name")
        if opts.pop("write_mode", "overwrite") != "overwrite":
            raise ShapeError("the lakehouse sink accepts only write_mode=overwrite")
        opts["format"] = _check_format(opts.get("format", "parquet"))
        unknown = {key: None for key in opts if key not in {"format", "credential", "filesystem"}}
        _unknown(self.name, unknown)
        return uri, keys

    def preflight(self, uri: str, tables: Mapping[str, Mapping[str, Any]]) -> None:
        destinations: set[str] = set()
        for table, options in tables.items():
            opts = dict(options)
            physical = _prefixed_table(table, opts)
            root, keys = self._options(uri, physical, opts)
            folder = keys.get("directory") or onelake.join(root, physical)
            filename = keys.get("file_name") or f"part-0001.{opts['format']}"
            destination = onelake.join(folder, filename)
            if destination in destinations:
                raise ShapeError("multiple input tables select the same Lakehouse file")
            destinations.add(destination)

    def write(self, uri: str, table: str, batches: Iterable[pa.RecordBatch], **options: Any) -> int:
        opts = dict(options)
        table = _prefixed_table(table, opts)
        with _redacted_errors(uri if "?" in uri or "@" in uri and "://" in uri else None):
            root, keys = self._options(uri, table, opts)
            writer = LakehouseWriter(root, **opts)
            return writer.write_table(table, batches, **keys)
        raise AssertionError("unreachable")


def _prepare_constraints(sink: Any, uri: str, tables: Mapping[str, Mapping[str, Any]]) -> Any:
    """Use one lazy SQL connection after all destination options and DDL are validated."""
    with ExitStack() as stack:
        planned: dict[str, dict[str, Any]] = {}
        connection: Any = None
        first: Any = None
        for logical, options in tables.items():
            given = dict(options)
            given.pop("first_batch", None)
            table = _prefixed_table(logical, given)
            writer, write_options = stack.enter_context(sink._constraint_writer(uri, given))
            db = writer.db
            identity = (db.connection_string, db._injected, db._credential, db._connect)
            if first is None:
                first, connection = identity, db
            elif identity != first:
                raise ShapeError(
                    "constraint preparation needs the same connection options for every table"
                )
            if table in planned:
                raise ShapeError(f"duplicate constraint target {table!r}")
            planned[table] = {**write_options, "schema_name": writer.schema_name}
        if connection is not None:
            transaction = prepare_constraint_tables(connection, planned)
            if transaction is not None:
                # The coordinator now closes this connection after every worker drains.
                connection._injected = transaction.connection
                return transaction


def _table_artifact(
    uri: str, table: str, schema: pa.Schema, options: dict[str, Any], *, warehouse: bool
) -> str:
    """Use the same checked constraints and table DDL as the live writer."""
    query = parse_qs(urlsplit(uri).query)
    table = _prefixed_table(table, options)
    schema_name = str(options.get("schema_name") or query.get("schema", ["dbo"])[0])
    ddl = constraint_plan(schema_name, table, schema, warehouse, options)
    sql = _tsql.create_table_sql(
        schema_name,
        table,
        schema,
        warehouse=warehouse,
        columns=options.get("columns"),
        primary_key=options.get("primary_key") or (),
        constraint_ddl=ddl,
        warehouse_identity=warehouse,
    )
    qualified = _tsql.qualified(schema_name, table)
    alters = [
        alter_table_add(qualified, clause, use_go=False)
        for clause in (*ddl.after_create, *ddl.foreign_keys)
    ]
    notes = ["-- " + script_comment(note) for note in ddl.notes]
    return "\n".join([*notes, sql + ";" if alters else sql, *alters])


class SqlDatabaseSink:
    name = "sql-database"
    schemes = ("sql-database",)

    prepare_constraints = _prepare_constraints

    @staticmethod
    def validate_target(uri: str) -> None:
        parts = _target_parts(uri, "sql-database")
        database = unquote(parts.path.strip("/"))
        if not database or "/" in database or parts.query or "?" in uri or "#" in uri:
            raise ShapeError("use sql-database://<host>[:port]/<database> and sink options")

    def preflight(self, uri: str, tables: Mapping[str, Mapping[str, Any]]) -> None:
        for table, options in tables.items():
            opts = dict(options)
            physical = _prefixed_table(table, opts)
            connection_string = str(opts.get("connection_string") or "")
            with _redacted_errors(
                connection_string, *_pwd_values(connection_string), opts.get("token")
            ):
                with self._constraint_writer(uri, opts, physical):
                    pass

    def ddl(self, uri: str, table: str, schema: pa.Schema, **options: Any) -> str:
        """CREATE TABLE and declared constraints without signing in."""
        return _table_artifact(uri, table, schema, options, warehouse=False)

    def write(self, uri: str, table: str, batches: Iterable[pa.RecordBatch], **options: Any) -> int:
        opts = dict(options)
        connection_string = str(opts.get("connection_string") or "")
        with _redacted_errors(
            connection_string, *_pwd_values(connection_string), opts.get("token")
        ):
            table = _prefixed_table(table, opts)
            with self._constraint_writer(uri, opts, table) as (writer, keys):
                return writer.write_table(table, batches, **keys)
        raise AssertionError("unreachable")

    @contextmanager
    def _constraint_writer(
        self, uri: str, opts: dict[str, Any], table: str | None = None
    ) -> Iterator[tuple[SqlDatabaseWriter, dict[str, Any]]]:
        if not opts.get("connection_string") and opts.get("connection") is None:
            self.validate_target(uri)
        conn = connection_string_for(uri, opts, "sql-database")
        credential = opts.pop("credential", None)
        if token := _supplied_token(opts):
            if credential is not None:
                raise ShapeError("supply either credential or token")
            credential = token
        connection = opts.pop("connection", None)
        schema_name = opts.pop("schema_name", "dbo")
        keys = _take(
            opts,
            (
                "write_mode",
                "batch_size",
                "commit_rows",
                "columns",
                "primary_key",
                "schema",
                "foreign_keys",
                "unique",
                "checks",
                "defaults",
                "prepared_constraints",
                "_constraint_transaction",
            ),
        )
        _unknown(self.name, opts)
        for name in ("commit_rows", "batch_size"):
            if name in keys:
                keys[name] = _whole(name, keys[name])
        _tsql.ident(schema_name)
        if table is not None:
            plan_write(
                table,
                mode=keys.get("write_mode", "create"),
                columns=keys.get("columns"),
                primary_key=keys.get("primary_key") or (),
            )
        with SqlDatabaseWriter(
            conn,
            credential=credential,
            connection=connection,
            warehouse=False,
            schema_name=schema_name,
        ) as writer:
            yield writer, keys


class WarehouseSink:
    name = "warehouse"
    schemes = ("warehouse",)

    prepare_constraints = _prepare_constraints

    def ddl(self, uri: str, table: str, schema: pa.Schema, **options: Any) -> str:
        """CREATE TABLE and declared constraints without signing in."""
        return _table_artifact(uri, table, schema, options, warehouse=True)

    def write(self, uri: str, table: str, batches: Iterable[pa.RecordBatch], **options: Any) -> int:
        opts = dict(options)
        table = _prefixed_table(table, opts)
        with self._constraint_writer(uri, opts) as (writer, keys):
            return writer.write_table(table, batches, **keys)

    @contextmanager
    def _constraint_writer(
        self, uri: str, opts: dict[str, Any]
    ) -> Iterator[tuple[WarehouseWriter, dict[str, Any]]]:
        query = parse_qs(urlsplit(uri).query, keep_blank_values=True)
        if any(key.lower() == "token" for key in query):
            raise ShapeError("pass the token in sink options")
        conn = connection_string_for(uri, opts, "warehouse")
        token = _supplied_token(opts)
        credential = opts.pop("credential", None)
        connection = opts.pop("connection", None)
        filesystem = opts.pop("filesystem", None)
        if token is not None and connection is not None:
            raise ShapeError("use either a token or an open connection")
        with WarehouseWriter(
            conn,
            opts.pop("staging_path", None),
            credential=token if token is not None else credential,
            connection=connection,
            filesystem=filesystem,
            storage=Storage(credential=credential, filesystem=filesystem) if token else None,
            schema_name=opts.pop("schema_name", query.get("schema", ["dbo"])[0]),
        ) as writer:
            keys = _take(
                opts,
                (
                    "write_mode",
                    "chunk_rows",
                    "columns",
                    "primary_key",
                    "schema",
                    "foreign_keys",
                    "unique",
                    "checks",
                    "defaults",
                    "prepared_constraints",
                ),
            )
            _unknown(self.name, opts)
            yield writer, keys


class SynapseSink:
    """Rows into a Synapse dedicated SQL pool: Parquet staged in ADLS Gen2, one ``COPY INTO``.

    ``synapse://<workspace>.sql.azuresynapse.net/<pool>`` plus the options below; see
    :class:`~shape_fabric.synapse.SynapseWriter`. Sign in with ``credential`` (Microsoft Entra,
    the plugin's ``--auth`` modes) or give ``connection_string`` (``--auth sql`` adds the login).
    A password, token or key is never accepted in the URI, which has no user part, and never
    appears in a message or a log record. ``connect`` is a test seam, with the signature of
    ``shape_fabric._tsql.connect``.
    """

    name = "synapse"
    schemes = ("synapse",)

    def __init__(self, *, connect: Callable[..., Any] | None = None) -> None:
        self._connect = connect

    def ddl(self, uri: str, table: str, schema: pa.Schema, **options: Any) -> str:
        """The pool's DDL, including checked distribution/index options, without sign-in."""
        from urllib.parse import parse_qs

        from .synapse import table_options

        query = parse_qs(urlsplit(uri).query)
        table = _prefixed_table(table, dict(options))
        return _tsql.create_table_sql(
            str(options.get("schema_name") or query.get("schema", ["dbo"])[0]),
            table,
            schema,
            warehouse=True,
            synapse=True,
            columns=options.get("columns"),
            primary_key=options.get("primary_key") or (),
            options=table_options(options.get("distribution"), options.get("index"), schema),
        )

    def write(self, uri: str, table: str, batches: Iterable[pa.RecordBatch], **options: Any) -> int:
        opts = dict(options)
        table = _prefixed_table(table, opts)
        secrets = [str(v) for k in ("connection_string",) if (v := opts.get(k))]
        secrets += _pwd_values(str(opts.get("connection_string") or ""))
        masked: BaseException | None = None
        try:
            return self._write(uri, table, batches, opts)
        except Exception as exc:
            chain: list[BaseException] = []
            seen: BaseException | None = exc
            while seen is not None and len(chain) < 8:
                chain.append(seen)
                seen = seen.__cause__ or seen.__context__
            if not any(sec in str(e) for e in chain for sec in secrets):
                raise
            text = str(exc)
            for secret in secrets:
                text = text.replace(secret, "***")
            masked = type(exc)(text)
        raise masked from None

    def _write(
        self, uri: str, table: str, batches: Iterable[pa.RecordBatch], opts: dict[str, Any]
    ) -> int:
        given = opts.pop("connection_string", None)
        connection = opts.pop("connection", None)
        conn = str(given) if given else None
        host_and_pool = self._parse(uri)
        if conn is None and connection is None:
            conn = str(build_connection_string(*host_and_pool))
        with SynapseWriter(
            conn,
            opts.pop("staging_path", None),
            credential=opts.pop("credential", None),
            connection=connection,
            connect=self._connect,
            filesystem=opts.pop("filesystem", None),
            schema_name=opts.pop("schema_name", "dbo"),
            copy_identity=opts.pop("copy_identity", "managed_identity"),
        ) as writer:
            keys = _take(
                opts,
                (
                    "write_mode",
                    "chunk_rows",
                    "columns",
                    "primary_key",
                    "schema",
                    "distribution",
                    "index",
                ),
            )
            commit_rows = opts.pop("commit_rows", None)
            _unknown(self.name, opts)
            if commit_rows is not None and (
                isinstance(commit_rows, bool) or not isinstance(commit_rows, int) or commit_rows < 1
            ):
                raise ShapeError("commit_rows must be a positive integer")
            log.debug("writing table %r to %s", table, writer.destination)
            if commit_rows is None:
                rows = writer.write_table(table, batches, **keys)
            else:
                rows = self._write_in_loads(writer, table, batches, keys, commit_rows)
            log.debug("wrote %d rows of table %r to %s", rows, table, writer.destination)
            return rows

    @staticmethod
    def _write_in_loads(
        writer: SynapseWriter,
        table: str,
        batches: Iterable[pa.RecordBatch],
        keys: dict[str, Any],
        commit_rows: int,
    ) -> int:
        """One staged ``COPY INTO`` and commit per run of input batches that reaches
        ``commit_rows`` rows (rounded up to whole batches: a ``COPY INTO`` is too heavy a
        statement to run per row), so readers see rows during a stream. The first load applies
        ``write_mode``; the others append. A failure keeps what was committed."""
        total = 0
        mode = keys.get("write_mode", "create")
        group: list[pa.RecordBatch] = []
        waiting = 0

        def load() -> None:
            nonlocal total, mode, group, waiting
            try:
                total += writer.write_table(table, group, **{**keys, "write_mode": mode})
            except Exception as exc:
                if not total:
                    raise
                failure = WriteError(
                    f"{exc}; {total} rows were committed before it failed", rows_committed=total
                )
                raise failure from None
            mode, group, waiting = "append", [], 0

        for batch in batches:
            group.append(batch)
            waiting += batch.num_rows
            if waiting >= commit_rows:
                load()
        if group or not total:
            load()  # the rest, or the (empty) table of a stream that gave no rows
        return total

    def _parse(self, uri: str) -> tuple[str, str]:
        """The workspace's SQL endpoint and the pool of ``synapse://<endpoint>/<pool>``."""
        try:
            parts = urlsplit(uri)
            port = parts.port
        except (ValueError, AttributeError):
            raise ShapeError("the destination is not a valid URI") from None
        if parts.scheme != "synapse":
            raise ShapeError("the destination scheme must be synapse")
        if parts.password is not None or parts.username is not None:
            raise ShapeError(
                "the destination has no user part: a Synapse sink signs in with credential= "
                "or --auth (a password must never be part of the URI)"
            )
        if parts.query:
            secret = any(w in parts.query.lower() for w in ("pw", "pass", "secret", "token", "key"))
            hint = "; a password or token must never be part of the URI" if secret else ""
            raise ShapeError(f"the Synapse destination takes no query parameters{hint}")
        host = (parts.hostname or "").lower()
        if host.endswith("-ondemand.sql.azuresynapse.net"):
            raise ShapeError(
                "a serverless SQL pool (-ondemand) cannot be written to; use the dedicated "
                "pool's endpoint, <workspace>.sql.azuresynapse.net"
            )
        pool = unquote(parts.path.lstrip("/"))
        if not SYNAPSE_HOST.match(host) or port or not pool or "/" in pool:
            raise ShapeError(
                "the destination must be synapse://<workspace>.sql.azuresynapse.net/<pool>"
            )
        return host, pool


_CONN_KEYS = (
    "user",
    "password",
    "auth",
    "driver",
    "encrypt",
    "trust_server_certificate",
    "timeout",
)
_URI_KEYS = frozenset(
    {
        *_CONN_KEYS,
        "schema",
        "table",
        "write_mode",
        "batch_size",
        "commit_rows",
        "identity",
        "constraints",
    }
) - {"password"}
_WRITE_KEYS = (
    "write_mode",
    "batch_size",
    "commit_rows",
    "columns",
    "primary_key",
    "schema",
    "identity",
    "constraints",
    "identity_references",
    "foreign_keys",
    "unique",
    "checks",
    "defaults",
    "prepared_constraints",
    "_constraint_transaction",
)


def _flag(name: str, value: Any) -> bool:
    if isinstance(value, bool):
        return value
    text = str(value).strip().lower()
    if text in ("1", "true", "yes", "on"):
        return True
    if text in ("0", "false", "no", "off"):
        return False
    raise ShapeError(f"{name} must be true or false")


def _whole(name: str, value: Any) -> int:
    try:
        number = int(str(value))
    except ValueError:
        raise ShapeError(f"{name} must be a positive integer") from None
    if isinstance(value, bool) or number < 1:
        raise ShapeError(f"{name} must be a positive integer")
    return number


def _uri_password(uri: str) -> str | None:
    try:
        password = urlsplit(uri).password
    except ValueError:
        return None
    return unquote(password) if password else None


_PWD = re.compile(r"(?i)\b(?:pwd|password|access ?token)\s*=\s*(\{(?:[^}]|\}\})*\}|[^;]*)")


def _pwd_values(connection_string: str) -> list[str]:
    """The password and token values inside a connection string (so they can be masked)."""
    found = []
    for match in _PWD.finditer(connection_string):
        value = match.group(1).strip()
        if value.startswith("{") and value.endswith("}"):
            value = value[1:-1].replace("}}", "}")
        if value:
            found.append(value)
    return found


class SqlServerSink:
    """Rows into a live SQL Server, Azure SQL database, Fabric SQL database or Warehouse.

    ``mssql://[user[:password]@]host[:port]/database?schema=dbo&write_mode=append`` (or
    ``sqlserver://``) plus the options below; an option beats the same name in the URI. The rows
    go through :class:`~shape_fabric.sqldb.SqlDatabaseWriter` (parameterised bulk ``INSERT``;
    ``write_mode`` is ``create`` (the default), ``append``, ``truncate`` or ``replace``).

    * ``credential``: signs in with Microsoft Entra (``get_token(scope)`` or a function
      ``scope -> token``); without it the login is ``user`` and ``password`` (a SQL login).
    * ``auth="token", token=...``: sign in with a supplied Entra bearer or an ``env://NAME``
      reference.
    * ``connection_string`` (ODBC or ADO.NET form) or an open ``connection`` replace the URI's
      host and database.
    * ``commit_rows``: commit every N rows while the batches are consumed, so a reader sees them
      as they arrive (streaming); the default is one transaction for the whole call, which
      includes a ``truncate``'s ``TRUNCATE`` and a ``replace``'s ``DROP TABLE``: a failed write
      keeps the old rows.
    * ``batch_size`` (rows per round trip), ``schema_name`` (default ``dbo``), ``columns``,
      ``primary_key`` and ``schema`` (an Arrow schema, to create an empty table) as the writer.
    * ``write_mode=upsert``: each batch is merged into the table on its primary key (``MERGE``), so
      rerunning the same load leaves the same rows; a table without a primary key is refused.
    * ``identity=keep`` (default) or ``server``: a ``columns`` entry with ``identity`` is created as
      ``BIGINT IDENTITY(start, step)``; ``keep`` inserts the generated keys with
      ``SET IDENTITY_INSERT ... ON``, ``server`` leaves the column out (refused when
      ``identity_references`` lists a foreign key that points at it).
    * ``constraints=keep`` (default) or ``disable``: ``disable`` runs ``NOCHECK CONSTRAINT ALL``
      before loading a table that already exists and ``WITH CHECK CHECK CONSTRAINT ALL`` after; a
      constraint that does not hold ends the call with exit code 1 (``ConstraintError``).
    * ``preflight(uri, {table: options})`` checks all of these for a whole run before it writes.

    A secret (``password``, ``connection_string``, a password in the URI) is never part of an
    exception message or a log record; give them as options or in the environment of the caller,
    never on a command line. ``connect`` is a test seam, with the signature of
    ``shape_fabric._tsql.connect``.
    """

    name = "sqlserver"
    schemes = ("mssql", "sqlserver")

    def ddl(self, uri: str, table: str, schema: pa.Schema, **options: Any) -> str:
        """CREATE TABLE and declared constraints without signing in."""
        return _table_artifact(uri, table, schema, options, warehouse=False)

    def __init__(self, *, connect: Callable[..., Any] | None = None) -> None:
        self._connect = connect

    def write(self, uri: str, table: str, batches: Iterable[pa.RecordBatch], **options: Any) -> int:
        opts = dict(options)
        table = _prefixed_table(table, opts)
        secrets = [str(v) for k in ("password", "connection_string") if (v := opts.get(k))]
        secrets += _pwd_values(str(opts.get("connection_string") or ""))
        if (from_uri := _uri_password(uri)) is not None:
            secrets.append(from_uri)
        masked: BaseException | None = None
        try:
            return self._write(uri, table, batches, opts)
        except Exception as exc:
            chain: list[BaseException] = []
            seen: BaseException | None = exc
            while seen is not None and len(chain) < 8:
                chain.append(seen)
                seen = seen.__cause__ or seen.__context__
            if not any(sec in str(e) for e in chain for sec in secrets):
                raise
            # a driver or a caller put a secret into a message: mask it and drop the chain
            text = str(exc)
            for secret in secrets:
                text = text.replace(secret, "***")
            masked = type(exc)(text)
        raise masked from None  # outside the handler, so no __context__ keeps the original

    def _write(
        self, uri: str, table: str, batches: Iterable[pa.RecordBatch], opts: dict[str, Any]
    ) -> int:
        with self._constraint_writer(uri, opts) as (writer, write_opts):
            log.debug("writing table %r to %s", table, writer.destination)
            rows = writer.write_table(table, batches, **write_opts)
            log.debug("wrote %d rows of table %r to %s", rows, table, writer.destination)
            return rows

    prepare_constraints = _prepare_constraints

    @contextmanager
    def _constraint_writer(
        self, uri: str, opts: dict[str, Any]
    ) -> Iterator[tuple[SqlDatabaseWriter, dict[str, Any]]]:
        credential = opts.pop("credential", None)
        connection = opts.pop("connection", None)
        kerberos = opts.pop("kerberos", None)  # a KerberosSession (--auth kerberos on Linux/macOS)
        trusted = bool(opts.pop("trusted_connection", False)) or kerberos is not None
        schema_name = opts.pop("schema_name", None)
        given = opts.pop("connection_string", None)
        conn_opts = {k: opts.pop(k) for k in _CONN_KEYS if k in opts}
        if "token" in opts:
            conn_opts["token"] = opts.pop("token")
        write_opts = {k: opts.pop(k) for k in _WRITE_KEYS if k in opts}
        _unknown(self.name, opts)
        conn = str(given) if given else None
        # The URI's write options and schema apply either way; a connection string (or an open
        # connection) replaces only how the sink connects.
        query, parts = self._parse(uri)
        if "schema" in query and schema_name is None:
            schema_name = query.pop("schema")
        for key in ("write_mode", "batch_size", "commit_rows", "identity", "constraints"):
            if key in query:
                write_opts.setdefault(key, query[key])
        if "auth" in query and ("token" in conn_opts or query["auth"].lower() == "token"):
            conn_opts.setdefault("auth", query["auth"])
        token = _supplied_token(conn_opts)
        if token is not None:
            if credential is not None or connection is not None or trusted:
                raise ShapeError("use a token without credential, an open connection or Kerberos")
            credential = token
            query.pop("auth", None)
        if not given:
            for key in _CONN_KEYS:
                if key in query:
                    conn_opts.setdefault(key, query[key])
            if connection is None:
                conn = self._connection_string(parts, conn_opts, credential, trusted)
        for key in ("batch_size", "commit_rows"):
            if key in write_opts:
                write_opts[key] = _whole(key, write_opts[key])
        connect = self._connect
        if kerberos is not None:  # KRB5CCNAME is set for the call that opens the connection only
            connect = kerberos.wrap(connect or _tsql.connect)
        with SqlDatabaseWriter(
            conn,
            credential=credential,
            connection=connection,
            connect=connect,
            schema_name=str(schema_name or "dbo"),
        ) as writer:
            yield writer, write_opts

    def preflight(self, uri: str, tables: Mapping[str, Mapping[str, Any]]) -> None:
        """Refuse an impossible combination of write options for any of ``tables`` (each value is
        the options that table's ``write`` would get) before the first table is written."""
        query, _ = self._parse(uri)
        for table, given in tables.items():
            options = {**query, **given}
            plan_write(
                table,
                mode=str(options.get("write_mode", "create")),
                identity=options.get("identity", "keep"),
                constraints=options.get("constraints", "keep"),
                columns=options.get("columns"),
                primary_key=options.get("primary_key") or (),
                identity_references=options.get("identity_references") or (),
            )

    def _parse(self, uri: str) -> tuple[dict[str, str], Any]:
        parts = urlsplit(uri)
        query: dict[str, str] = {}
        for key, value in parse_qsl(parts.query, keep_blank_values=True):
            if key.lower() == "token":
                raise ShapeError("pass the token in sink options")
            if key not in _URI_KEYS:
                secret = any(w in key.lower() for w in ("pw", "pass", "secret", "token"))
                hint = "; a password is never accepted in the query" if secret else ""
                raise ShapeError(f"unknown query parameter {key!r} in the sink URI{hint}")
            query[key] = value
        query.pop("table", None)
        return query, parts

    def _connection_string(
        self, parts: Any, conn_opts: dict[str, Any], credential: Any, trusted: bool = False
    ) -> str:
        try:
            port = parts.port
        except ValueError:
            raise ShapeError("the sink URI has no usable port") from None
        database = unquote(parts.path.lstrip("/")).split("/")[0]
        if parts.scheme not in self.schemes or not parts.hostname or not database:
            raise ShapeError(
                "give connection_string or connection, or a URI of the form "
                "mssql://<host>[:port]/<database>"
            )
        if str(conn_opts.pop("auth", "sql")).lower() != "sql":
            raise ShapeError(
                "the sink signs in with a SQL login (user and password) or with credential=; "
                "pass credential= for Microsoft Entra"
            )
        user = conn_opts.pop("user", None) or (unquote(parts.username) if parts.username else None)
        password = conn_opts.pop("password", None) or _uri_password(parts.geturl())
        if credential is not None and (user or password):
            raise ShapeError("use either credential= or a user and password, not both")
        if trusted and (user or password or credential is not None):
            raise ShapeError(
                "--auth kerberos signs in with the ticket: leave out the user, the password "
                "and credential="
            )
        extra: dict[str, Any] = {"extra": {"Trusted_Connection": "yes"}} if trusted else {}
        if "driver" in conn_opts:
            extra["driver"] = str(conn_opts["driver"])
        for key in ("encrypt", "trust_server_certificate"):
            if key in conn_opts:
                extra[key] = _flag(key, conn_opts[key])
        if "timeout" in conn_opts:
            extra["timeout"] = _whole("timeout", conn_opts["timeout"])
        server = f"{parts.hostname},{port}" if port else str(parts.hostname)
        return str(build_connection_string(server, database, user=user, password=password, **extra))


class EventhouseSink:
    name = "eventhouse"
    schemes = ("eventhouse",)
    streaming_error = "enable the eventhouse emitter to stream to this Eventhouse destination"

    @staticmethod
    def validate_target(uri: str) -> None:
        EventhouseSink._target(uri)

    @staticmethod
    def _target(uri: str) -> EventhouseTarget:
        parts = _target_parts(uri, "eventhouse")
        query = parse_qsl(parts.query, keep_blank_values=True)
        if query and (
            len(query) != 1
            or query[0][0] != "tls"
            or query[0][1].lower() not in {"true", "false", "1", "0", "yes", "no"}
        ):
            raise ShapeError("the eventhouse:// target accepts only the tls query option")
        try:
            target = parse_uri(uri)
            kql_identifier(target.database)
            if target.table is not None:
                kql_identifier(target.table)
        except (ValueError, ShapeError):
            raise ShapeError("use eventhouse://<query-host>/<database>[/<table>]") from None
        return target

    def _options(self, opts: dict[str, Any]) -> dict[str, Any]:
        keys = _take(opts, ("write_mode", "kql_table", "max_request_bytes", "schema"))
        _unknown(self.name, opts)
        check_mode(keys.get("write_mode", "create"))
        if name := keys.get("kql_table"):
            kql_identifier(name)
        if "max_request_bytes" in keys:
            keys["max_request_bytes"] = _whole("max_request_bytes", keys["max_request_bytes"])
        return keys

    def ddl(self, uri: str, table: str, schema: pa.Schema, **options: Any) -> str:
        """Render an offline KQL table artifact, including diagnostics as KQL comments."""
        target = self._target(uri)
        table = _prefixed_table(table, options)
        if not len(schema):
            raise ShapeError("an Eventhouse table needs at least one column")
        properties = {}
        for key in ("docstring", "folder"):
            value = options.get(key)
            if value is not None and not isinstance(value, str):
                raise ShapeError(f"Eventhouse {key} must be a string")
            properties[key] = value
        unsupported = [
            key
            for key in ("primary_key", "foreign_keys", "unique", "checks", "defaults")
            if options.get(key)
        ]
        columns = (options.get("columns") or {}).values()
        if any(not field.nullable for field in schema) or any(
            col.get("nullable") is False for col in columns
        ):
            unsupported.append("not_null")
        if any(col.get("identity") for col in columns):
            unsupported.append("identity")
        command = create_table_command(
            options.get("kql_table") or target.table or table,
            schema,
            artifact=True,
            docstring=properties["docstring"],
            folder=properties["folder"],
        )
        return "\n".join(
            [f"// Eventhouse tables do not support {key}." for key in unsupported] + [command]
        )

    def preflight(self, uri: str, tables: Mapping[str, Mapping[str, Any]]) -> None:
        target = self._target(uri)
        destinations: set[str] = set()
        for table, options in tables.items():
            opts = dict(options)
            table = _prefixed_table(table, opts)
            _take(opts, ("token", "credential", "transport"))
            keys = self._options(opts)
            physical = keys.get("kql_table") or target.table or table
            kql_identifier(physical)
            if physical in destinations:
                raise ShapeError("multiple input tables select the same Eventhouse table")
            destinations.add(physical)

    def write(self, uri: str, table: str, batches: Iterable[pa.RecordBatch], **options: Any) -> int:
        opts = dict(options)
        self.validate_target(uri)
        table = _prefixed_table(table, opts)
        auth = _take(opts, ("token", "credential", "transport"))
        with _redacted_errors(auth.get("token"), os.environ.get(ENV_TOKEN)):
            keys = self._options(opts)
            writer = EventhouseWriter(uri, **auth)
            return writer.write_table(table, batches, **keys)
        raise AssertionError("unreachable")


class EventstreamSink:
    name = "eventstream"
    schemes = ("eventstream",)

    def write(self, uri: str, table: str, batches: Iterable[pa.RecordBatch], **options: Any) -> int:
        opts = dict(options)
        table = _prefixed_table(table, opts)
        writer = EventstreamWriter(
            uri,
            connection_string=opts.pop("connection_string", None),
            envelope=opts.pop("envelope", "flat"),
            partition_key=opts.pop("partition_key", "table"),
        )
        _unknown(self.name, opts)
        try:
            return writer.write_table(table, batches)
        finally:
            writer.close()


def _prefixed_table(table: str, options: dict[str, Any]) -> str:
    """All Fabric sink adapters honour the same physical table prefix."""
    prefix = options.pop("table_prefix", "") or ""
    if not isinstance(prefix, str):
        raise ShapeError("table_prefix must be a string")
    references = options.get("foreign_keys")
    if prefix and isinstance(references, list):
        options["foreign_keys"] = [
            {**reference, "ref_table": prefix + reference["ref_table"]}
            if isinstance(reference, Mapping) and isinstance(reference.get("ref_table"), str)
            else reference
            for reference in references
        ]
    return prefix + table
