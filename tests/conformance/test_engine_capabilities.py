"""R1 file workflows and account-free engine discovery."""

from importlib import metadata

import pyarrow as pa

import shape
from shape.plugins.host import PluginHost
from shape.plugins.registry import register_builtins


def test_discovery_uses_installed_metadata_without_loading_plugins(monkeypatch):
    def forbidden(*args, **kwargs):
        raise AssertionError("discovery must not load an adapter")

    monkeypatch.setattr(PluginHost, "get", forbidden)
    monkeypatch.setattr(metadata.EntryPoint, "load", forbidden)
    installed = metadata.entry_points()
    inventory = shape.engine_capabilities()
    for group in ("shape.sources", "shape.sinks"):
        names = {adapter.name for adapter in inventory if adapter.group == group}
        assert {entry.name for entry in installed.select(group=group)} <= names
    csv, = shape.engine_capabilities(platform="csv", operation="read_table", adapter="csv")
    assert csv.schemes == ("file",)
    assert csv.registration == "entry_point"
    assert csv.availability == "dependencies_present"


def test_source_tree_fallback_and_operation_selection():
    host = PluginHost(entry_points=lambda: [])
    register_builtins(host)
    csv, = shape.engine_capabilities(
        platform="csv", operation="schema_artifact", adapter="csv", host=host
    )
    parquet, = shape.engine_capabilities(
        platform="parquet", operation="schema_artifact", adapter="parquet", host=host
    )
    assert csv.registration == parquet.registration == "builtin_fallback"
    assert [op.evidence_kind for op in csv.operations if op.name == "schema_artifact"] == [
        "headers"
    ]
    assert [op.evidence_kind for op in parquet.operations if op.name == "schema_artifact"] == [
        "physical_schema"
    ]
    assert not shape.engine_capabilities(platform="csv", operation="apply_schema", host=host)
    assert not shape.engine_capabilities(platform="azure-sql-database", host=host)


def test_csv_headers_quoted_values_type_override_and_profile(tmp_path):
    host = PluginHost()
    register_builtins(host)
    sink = host.get("shape.sinks", "csv")
    source = host.get("shape.sources", "csv")
    path = tmp_path / "orders.csv"
    schema = pa.schema([pa.field("quantity", pa.string(), nullable=False), ("note", pa.string())])
    uri = path.as_uri()

    assert sink.write(uri, "orders", [], schema=schema) == 0
    assert source.schema(uri).names == schema.names
    assert not source.schema(uri).equals(schema)
    assert sum(batch.num_rows for batch in source.read(uri)) == 0

    original = pa.Table.from_pylist(
        [{"quantity": "42", "note": 'with, comma and "quotes"'}], schema=schema
    )
    assert sink.write(uri, "orders", original.to_batches()) == 1
    assert source.schema(uri).field("quantity").type == pa.int64()
    opts = {"column_types": {"quantity": "string"}}
    recovered = pa.Table.from_batches(source.read(uri, csv=opts))
    assert recovered.to_pylist() == original.to_pylist()
    assert recovered.schema.field("quantity").type == pa.string()
    profile = shape.profile(path, types={"quantity": "string"})
    assert profile.tables[profile.name]["row_count"] == 1
    assert profile.tables[profile.name]["columns"]["quantity"]["dtype"] == "string"


def test_parquet_typed_empty_and_nested_round_trip(tmp_path):
    host = PluginHost()
    register_builtins(host)
    sink = host.get("shape.sinks", "parquet")
    source = host.get("shape.sources", "parquet")
    path = tmp_path / "orders.parquet"
    schema = pa.schema(
        [
            pa.field("id", pa.int32(), nullable=False),
            pa.field("detail", pa.struct([pa.field("price", pa.int32(), nullable=False)])),
            pa.field("tags", pa.list_(pa.field("element", pa.string(), nullable=False))),
        ]
    )

    assert sink.write(str(path), "orders", [], schema=schema) == 0
    assert source.schema(str(path)).equals(schema, check_metadata=True)
    assert sum(batch.num_rows for batch in source.read(str(path))) == 0

    original = pa.Table.from_pylist(
        [
            {"id": 1, "detail": {"price": 42}, "tags": ["a"]},
            {"id": 2, "detail": None, "tags": []},
            {"id": 3, "detail": {"price": 0}, "tags": None},
        ],
        schema=schema,
    )
    assert sink.write(str(path), "orders", original.to_batches()) == 3
    recovered_schema = source.schema(str(path))
    assert recovered_schema.equals(schema, check_metadata=True)
    assert pa.Table.from_batches(source.read(str(path)), recovered_schema).equals(original)
    profile = shape.profile(path)
    assert profile.tables[profile.name]["row_count"] == 3
    assert set(profile.tables[profile.name]["columns"]) == set(schema.names)
