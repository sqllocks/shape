"""R1 WP4 conformance across the T-SQL engine routes."""

import sys
from contextlib import closing
from types import SimpleNamespace
from urllib.parse import urlencode

import pyarrow as pa
import pytest
from shape_sqlserver import SqlServerError
from shape_sqlserver.testing import FakeColumn, FakeConnection, FakeForeignKey, FakeTable

import shape
from shape.errors import ShapeError
from shape.plugins.host import default_host

pytestmark = pytest.mark.conformance

SCHEMA_NAME = "sales]"
TABLE = "child] orders"
PARENT = "parent] orders"
KEY = ["tenant]", "id"]
FIELDS = [
    FakeColumn("tenant]", "int", False),
    FakeColumn("id", "bigint", False),
    FakeColumn("memo]", "nvarchar", True, max_length=24),
]
TSQL_SCHEMA = pa.schema(
    [
        pa.field("tenant]", pa.int32(), False),
        pa.field("id", pa.int64(), False),
        pa.field("memo]", pa.string()),
    ]
)
PLATFORMS = [
    ("sql-server", "sqlserver", "mssql", "tsql", "enforced"),
    ("azure-sql-database", "sqlserver", "mssql", "tsql", "enforced"),
    (
        "fabric-warehouse",
        "warehouse",
        "warehouse",
        "tsql-fabric-warehouse",
        "declared_not_enforced",
    ),
    ("fabric-sql-database", "sql-database", "sql-database", "tsql", "enforced"),
]


def selected(platform, operation):
    (capability,) = (
        candidate
        for candidate in shape.engine_capabilities(platform=platform, operation=operation)
        if candidate.group in {"shape.sources", "shape.sinks"}
    )
    return capability, next(op for op in capability.operations if op.name == operation)


def reader_uri(table=None):
    opts = {"schema": SCHEMA_NAME}
    if table:
        opts["table"] = table
    return "mssql://example.test/sales?" + urlencode(opts)


def fixture(*, metadata_only=False):
    return FakeConnection(
        [
            FakeTable(TABLE, FIELDS, [(2, 3, None), (1, 3, "memo")], SCHEMA_NAME, tuple(KEY)),
            FakeTable(PARENT, FIELDS, [(1, 3, "parent")], SCHEMA_NAME, tuple(KEY)),
        ],
        [FakeForeignKey("link]", TABLE, tuple(KEY), PARENT, tuple(KEY), SCHEMA_NAME)],
        fail_reads=[TABLE, PARENT] if metadata_only else [],
    )


@pytest.mark.parametrize("platform,writer,scheme,dialect,enforcement", PLATFORMS)
def test_discovery_pairs_shared_reader_with_the_endpoint_writer(
    platform, writer, scheme, dialect, enforcement
):
    read, read_op = selected(platform, "read_catalog")
    assert read.name == "mssql" and read_op.entry_point == "Source.read_catalog"
    assert read_op.key_enforcement == enforcement
    for operation in ("schema_artifact", "apply_schema", "write_rows"):
        write, op = selected(platform, operation)
        assert write.name == writer and scheme in write.schemes
        assert op.key_enforcement == enforcement
        if operation == "schema_artifact":
            assert op.ddl_dialect == dialect and not op.auth_inputs


@pytest.mark.parametrize("platform,writer,scheme,dialect,enforcement", PLATFORMS)
def test_catalog_is_schema_only_and_preserves_declared_composite_keys(
    platform, writer, scheme, dialect, enforcement
):
    source = default_host().get("shape.sources", "mssql")
    conn = fixture(metadata_only=True)
    cat = source.read_catalog(reader_uri(), platform=platform, connection=conn)
    assert cat.key_enforcement == enforcement
    assert [t.name for t in cat.tables] == [TABLE, PARENT]
    child = cat.tables[0]
    assert child.primary_key == KEY and child.arrow_schema == TSQL_SCHEMA
    ref = cat.foreign_keys["link]"]
    assert ref.child_columns == KEY and ref.parent_columns == KEY
    assert conn.statements and all("sys." in query.lower() for query in conn.statements)
    assert not conn.closed
    restricted = source.read_catalog(reader_uri(TABLE), platform=platform, connection=conn)
    assert [table.name for table in restricted.tables] == [TABLE]
    assert restricted.tables[0].row_count == 2


def test_shared_reader_profiles_bounded_rows_and_reads_the_selected_table():
    source = default_host().get("shape.sources", "mssql")
    conn = fixture()
    uri = reader_uri(TABLE)
    profile = source.profile_source(uri, connection=conn, sample_rows=1)
    assert profile.tables[TABLE]["sampled_rows"] == 1
    assert profile.tables[TABLE]["row_count"] == 2
    assert [b.num_rows for b in source.read(uri, connection=conn, batch_size=1)] == [1, 1]
    assert source.schema(uri, connection=conn) == TSQL_SCHEMA
    assert not conn.closed


@pytest.mark.parametrize("platform,writer,scheme,dialect,enforcement", PLATFORMS)
def test_ddl_renders_endpoint_constraints_and_arrow_nullability(
    platform, writer, scheme, dialect, enforcement
):
    sink = default_host().get("shape.sinks", writer)
    artifact = sink.ddl(
        f"{scheme}://example.test/database",
        TABLE,
        TSQL_SCHEMA.append(pa.field("required", pa.bool_(), nullable=False)),
        schema_name=SCHEMA_NAME,
        primary_key=KEY,
        columns={"memo]": {"max_length": 12}},
        unique=[["memo]"]],
        defaults={"memo]": "none"},
        foreign_keys=[{"name": "link]", "columns": KEY, "ref_table": PARENT, "ref_columns": KEY}],
    )
    sql = "\n".join(line for line in artifact.splitlines() if not line.startswith("--"))
    assert "CREATE TABLE [sales]]].[child]] orders]" in sql
    assert "[tenant]]] INT NOT NULL" in sql
    assert "[required] BIT NOT NULL" in sql
    assert "FOREIGN KEY ([tenant]]], [id])" in sql
    assert "REFERENCES [sales]]].[parent]] orders] ([tenant]]], [id])" in sql
    if platform == "fabric-warehouse":
        assert sql.count("NOT ENFORCED") == 3
        assert "DEFAULT" not in sql
    else:
        assert "NOT ENFORCED" not in sql
        assert "DEFAULT" in sql and "'none'" in sql


def test_warehouse_ddl_renders_bigint_identity_without_seed_or_step():
    sink = default_host().get("shape.sinks", "warehouse")
    uri = "warehouse://example.test/database"
    schema = pa.schema([pa.field("seq", pa.int64())])
    assert "BIGINT IDENTITY NOT NULL" in sink.ddl(
        uri, "t", schema, columns={"seq": {"identity": True}}
    )
    with pytest.raises(ShapeError, match="seed or increment"):
        sink.ddl(uri, "t", schema, columns={"seq": {"identity": {"start": 5, "step": 2}}})


def test_catalog_redacts_uri_credentials_and_driver_auth_errors(monkeypatch):
    source = default_host().get("shape.sources", "mssql")

    class DriverError(Exception):
        pass

    def login(*args, **kwargs):
        raise DriverError("login rejected pwd-sensitive-value")

    monkeypatch.setitem(sys.modules, "pyodbc", SimpleNamespace(Error=DriverError, connect=login))
    with pytest.raises(SqlServerError, match="source options") as uri_error:
        source.read_catalog("mssql://a:pwd-sensitive-value@example.test/db")
    assert "pwd-sensitive-value" not in str(uri_error.value)
    with pytest.raises(SqlServerError, match="could not connect") as login_error:
        source.read_catalog(reader_uri(), user="test", password="pwd-sensitive-value")
    assert "pwd-sensitive-value" not in str(login_error.value)


def test_warehouse_schema_only_create_leaves_staging_unopened(monkeypatch):
    from shape_fabric.testing import FakeSqlServer

    def connect_storage(**options):
        pytest.fail("empty table creation must not open OneLake staging")

    monkeypatch.setitem(sys.modules, "adlfs", SimpleNamespace(AzureBlobFileSystem=connect_storage))
    server = FakeSqlServer(warehouse=True)
    sink = default_host().get("shape.sinks", "warehouse")
    uri = "warehouse://warehouse.example.test/test"
    with closing(server.connect(uri)) as conn:
        assert (
            sink.write(
                uri,
                "empty",
                [],
                connection=conn,
                schema=TSQL_SCHEMA,
                primary_key=KEY,
                staging_path="onelake://workspace/lakehouse/Files",
            )
            == 0
        )
    assert server.rows("dbo", "empty") == []


def test_fabric_sql_database_uses_enforced_keys_on_its_registered_route():
    from shape_fabric.testing import FakeSqlServer

    server = FakeSqlServer()
    sink = default_host().get("shape.sinks", "sql-database")
    uri = "sql-database://database.example.test/test"
    text = "Server=endpoint.datawarehouse.fabric.microsoft.com;Database=test"
    with closing(server.connect("Server=sql-test")) as conn:
        assert (
            sink.write(
                uri,
                "empty",
                [],
                connection=conn,
                connection_string=text,
                schema=TSQL_SCHEMA,
                primary_key=KEY,
            )
            == 0
        )
    (ddl,) = [sql for sql in server.statements if sql.startswith("CREATE TABLE")]
    assert "PRIMARY KEY ([tenant]]], [id])" in ddl
    assert "NOT ENFORCED" not in ddl


def test_warehouse_copy_scopes_cleanup_and_identity_are_independent(monkeypatch):
    from shape_fabric import WriteError
    from shape_fabric.testing import FakeSqlServer, MemoryFS

    calls = []
    server = FakeSqlServer(warehouse=True)

    def get_token(scope):
        calls.append(scope)
        return SimpleNamespace(token="test-token", expires_on=4100000000)

    class Staging(MemoryFS):
        def __init__(self, **options):
            super().__init__()
            options["credential"].get_token("https://storage.azure.com/.default")
            server.files = self

    def connect_sql(text, **kwargs):
        assert 1256 in kwargs["attrs_before"]
        return server.connect(text)

    def fail_copy(sql, params):
        if sql.startswith("COPY INTO"):
            assert "IDENTITY_INSERT = 'ON'" in sql
            raise RuntimeError("recorded COPY failure")

    monkeypatch.setitem(sys.modules, "adlfs", SimpleNamespace(AzureBlobFileSystem=Staging))
    monkeypatch.setitem(
        sys.modules, "pyodbc", SimpleNamespace(connect=connect_sql, Error=RuntimeError)
    )
    server.fail = fail_copy
    sink = default_host().get("shape.sinks", "warehouse")
    batch = pa.RecordBatch.from_pydict({"id": [1, 2]})
    with pytest.raises(WriteError, match="recorded COPY failure"):
        sink.write(
            "warehouse://warehouse.example.test/test",
            "load",
            [batch],
            columns={"id": {"identity": True}},
            primary_key=["id"],
            credential=SimpleNamespace(get_token=get_token),
            staging_path="onelake://workspace/lakehouse/Files",
        )
    assert calls == ["https://database.windows.net/.default", "https://storage.azure.com/.default"]
    assert any("BIGINT IDENTITY NOT NULL" in sql for sql in server.statements)
    assert server.files.files == {}
    assert ("dbo", "load") not in server.tables


def test_warehouse_driver_diagnostic_masks_credential_token(monkeypatch):
    from shape_fabric._tsql import connect

    class DriverError(Exception):
        pass

    def login(*args, **kwargs):
        raise DriverError("rejected short-lived-bearer")

    monkeypatch.setitem(sys.modules, "pyodbc", SimpleNamespace(Error=DriverError, connect=login))
    with pytest.raises(ShapeError, match="could not connect: rejected") as failure:
        connect("Server=warehouse.example.test", lambda scope: "short-lived-bearer", retries=1)
    assert "short-lived-bearer" not in str(failure.value)
    assert failure.value.__context__ is None
