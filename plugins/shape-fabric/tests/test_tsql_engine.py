"""R1 WP4 conformance across the T-SQL engine routes."""

import sys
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
    (capability,) = shape.engine_capabilities(platform=platform, operation=operation)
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
