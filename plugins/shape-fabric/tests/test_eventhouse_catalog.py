"""Eventhouse catalog and schema artifacts (R1 WP3)."""

import json

import pyarrow as pa
import pytest
from shape_fabric.eventhouse_source import EventhouseSource
from shape_fabric.kusto import KustoClient, KustoTarget
from shape_fabric.testing import FakeKusto, FakeKustoReadTransport

import shape
from shape.errors import ShapeError
from shape.io.targets import sink_for_target

URI = "eventhouse://localhost/db?tls=false"
pytestmark = pytest.mark.conformance


def test_empty_catalog_uses_no_queries():
    fake = FakeKustoReadTransport({})
    catalog = EventhouseSource(transport=fake).read_catalog(URI)
    assert catalog.database == "db"
    assert catalog.tables == ()
    assert fake.queries == [".show tables"]


def test_catalog_preserves_declared_types_and_counts_without_queries():
    fake = FakeKustoReadTransport(
        {
            "z table's": ([("net amount", "decimal"), ("a-b", "bool")], [[2, True], [4, None]]),
            "a table": ([("id", "guid"), ("bag", "dynamic"), ("elapsed", "timespan")], []),
        },
        properties={"z table's": {"Folder": "sales/reporting", "DocString": "Owner's data"}},
    )
    endpoints = []

    def transport(method, url, headers, body, timeout):
        endpoints.append(url.rsplit("/", 1)[1])
        return fake(method, url, headers, body, timeout)

    source = EventhouseSource(transport=transport)
    catalog = source.read_catalog(URI)
    assert tuple(table.name for table in catalog.tables) == ("a table", "z table's")
    first, last = catalog.tables
    assert first.schema.types == [pa.string(), pa.string(), pa.duration("ns")]
    assert first.catalog_rows == 0
    assert last.folder == "sales/reporting"
    assert last.docstring == "Owner's data"
    assert last.catalog_rows == 2
    assert last.schema.field("net amount").type == pa.decimal256(57, 28)
    assert all(command.startswith(".show ") for command in fake.queries)
    assert endpoints and set(endpoints) == {"mgmt"}

    fake.queries.clear()
    (selected,) = source.read_catalog(URI + "&table=z+table%27s").tables
    assert selected == last
    assert ".show tables" not in fake.queries

    _, metadata = source.profile_tables(URI, sample_rows=1)
    assert metadata["z table's"]["sampled_rows"] == 1
    assert metadata["z table's"]["catalog_rows"] == 2


@pytest.mark.parametrize(
    "status,doc",
    [
        (403, {"error": "private-data"}),
        (200, {"Tables": [False]}),
        (200, {"Tables": [{"Columns": [{"ColumnName": "Other"}], "Rows": [["private-data"]]}]}),
        (200, {"Tables": [{"Columns": [{"ColumnName": "TableName"}], "Rows": [[8]]}]}),
        (200, {"Tables": [{"Columns": [{"ColumnName": "TableName"}], "Rows": [["T"], ["T"]]}]}),
    ],
)
def test_catalog_rejects_restricted_and_malformed_responses(status, doc):
    def respond(method, url, headers, body, timeout):
        assert url.endswith("/mgmt")
        return status, {}, json.dumps(doc).encode()

    with pytest.raises(ShapeError) as raised:
        EventhouseSource(transport=respond).read_catalog(URI)
    assert "private-data" not in str(raised.value)


@pytest.mark.parametrize(
    "columns",
    [
        [{"Name": "secret-data", "CslType": 1}],
        [{"Name": "a", "CslType": "int"}, {"Name": "a", "CslType": "int"}],
        [{"Name": "secret-data\n", "CslType": "int"}],
    ],
)
def test_catalog_rejects_malformed_table_schemas(columns):
    def respond(method, url, headers, body, timeout):
        assert url.endswith("/mgmt")
        assert json.loads(body)["csl"].endswith("schema as json")
        return (
            200,
            {},
            json.dumps(
                {
                    "Tables": [
                        {
                            "Columns": [{"ColumnName": "Schema"}],
                            "Rows": [[json.dumps({"OrderedColumns": columns})]],
                        }
                    ],
                }
            ).encode(),
        )

    with pytest.raises(ShapeError, match="schema is missing or malformed") as raised:
        EventhouseSource(transport=respond).read_catalog(URI + "&table=T")
    assert "secret-data" not in str(raised.value)


def test_artifact_uses_shared_kql_types_and_round_trips():
    kinds = [
        "long",
        "int",
        "real",
        "decimal",
        "datetime",
        "timespan",
        "bool",
        "string",
        "guid",
        "dynamic",
    ]
    fields = [(f"field {i}", kind) for i, kind in enumerate(kinds)]
    fake = FakeKustoReadTransport({"old": (fields, [])})
    (record,) = EventhouseSource(transport=fake).read_catalog(URI).tables
    _, sink = sink_for_target(URI)
    options = {
        "docstring": "Owner's table\nwith a second line",
        "folder": "sales\\reports",
        "primary_key": ["field 0"],
        "foreign_keys": [{"columns": ["field 0"]}],
        "unique": [["field 1"]],
        "checks": ["field 0 > 0"],
        "defaults": {"field 0": 1},
    }
    artifact = sink.ddl(URI, "new table's", record.schema, **options)
    assert artifact == sink.ddl(URI, "new table's", record.schema, **options)
    assert all(
        option in artifact
        for option in ("primary_key", "foreign_keys", "unique", "checks", "defaults")
    )
    assert "mapping" not in artifact and "policy" not in artifact
    (command,) = [line for line in artifact.splitlines() if line.startswith(".create-merge table")]
    assert command.startswith(".create-merge table ['new table\\'s']")
    assert ":decimal(" not in command and "['field 3']:decimal" in command
    assert (
        "with (docstring = 'Owner\\'s table\\nwith a second line', folder = 'sales\\\\reports')"
        in command
    )

    created = FakeKusto()
    KustoClient(KustoTarget("localhost", "db", False), transport=created).mgmt(command)
    types = created.column_types["new table's"]
    reader = EventhouseSource(
        transport=FakeKustoReadTransport({"new table's": (list(types.items()), [])})
    )
    (after,) = reader.read_catalog(URI).tables
    assert after.schema.equals(record.schema, check_metadata=True)


def test_capabilities_expose_eventhouse_catalog_and_offline_artifact():
    (catalog,) = shape.engine_capabilities(platform="eventhouse", operation="read_catalog")
    (artifact,) = shape.engine_capabilities(platform="eventhouse", operation="schema_artifact")
    assert catalog.group == "shape.sources"
    assert artifact.group == "shape.sinks"
    assert any(op.entry_point == "Source.read_catalog" for op in catalog.operations)
    (ddl,) = [op for op in artifact.operations if op.name == "schema_artifact"]
    assert ddl.entry_point == "Sink.ddl"
    assert ddl.auth_inputs == () and ddl.dependencies == () and ddl.dependency_options == ()


def test_generate_dry_run_reports_eventhouse_schema_and_keys(capsys):
    from shape.cli.main import main

    assert main(["generate", "retail", "--dry-run", "--to", URI]) == 0
    output = capsys.readouterr().out
    assert ".create-merge table" in output
    assert "Eventhouse tables do not support primary_key" in output
