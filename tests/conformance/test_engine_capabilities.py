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
    (csv,) = shape.engine_capabilities(platform="csv", operation="read_table", adapter="csv")
    assert csv.schemes == ("file",)
    assert csv.registration == "entry_point"
    assert csv.availability == "dependencies_present"


def test_source_tree_fallback_and_operation_selection():
    host = PluginHost(entry_points=lambda: [])
    register_builtins(host)
    (csv,) = shape.engine_capabilities(
        platform="csv", operation="schema_artifact", adapter="csv", host=host
    )
    (parquet,) = shape.engine_capabilities(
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
    assert not shape.engine_capabilities(
        platform="azure-sql-database", operation="write_rows", host=host
    )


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


def test_registered_schemes_match_owning_adapters():
    host = PluginHost()
    register_builtins(host)
    adapters = shape.engine_capabilities(host=host)
    checked = set()
    for cap in adapters:
        key = (cap.group, cap.name)
        if (
            cap.group not in {"shape.sources", "shape.sinks"}
            or cap.platform is None
            or key in checked
        ):
            continue
        checked.add(key)
        plugin = host.get(cap.group, cap.name)
        assert set(cap.schemes) == set(plugin.schemes), key
        for operation in cap.operations:
            owner, _, method = operation.entry_point.partition(".")
            if owner in {"Source", "Sink"}:
                assert callable(getattr(plugin, method)), (key, operation.name)


def test_missing_optional_dependency_and_unknown_adapter(monkeypatch):
    installed = metadata.distribution

    def without_delta(name):
        if name == "deltalake":
            raise metadata.PackageNotFoundError(name)
        return installed(name)

    monkeypatch.setattr(metadata, "distribution", without_delta)
    host = PluginHost(
        entry_points=lambda: [
            metadata.EntryPoint("other", "never_import_this:Adapter", "shape.sources"),
        ]
    )
    register_builtins(host)
    (unknown,) = shape.engine_capabilities(adapter="other", host=host)
    assert unknown.availability == "unverified"
    assert unknown.operations == ()
    (delta,) = shape.engine_capabilities(
        platform="delta", operation="write_rows", adapter="delta", host=host
    )
    assert delta.availability == "missing_dependencies"
    assert delta.missing_dependencies == ("deltalake",)
    (write,) = (op for op in delta.operations if op.name == "write_rows")
    assert write.missing_dependencies == delta.missing_dependencies


def test_registered_fabric_warehouse_keeps_sql_reads_and_dedicated_writes():
    host = PluginHost()
    register_builtins(host)
    if (
        host.record("shape.sources", "mssql") is None
        or host.record("shape.sinks", "warehouse") is None
    ):
        return
    (reader,) = shape.engine_capabilities(
        platform="fabric-warehouse", operation="read_catalog", host=host
    )
    (writer,) = shape.engine_capabilities(
        platform="fabric-warehouse", operation="write_rows", host=host
    )
    assert reader.name == "mssql"
    assert writer.name == "warehouse"
    (read,) = (op for op in reader.operations if op.name == "read_catalog")
    (write,) = (op for op in writer.operations if op.name == "write_rows")
    (ddl,) = (op for op in writer.operations if op.name == "schema_artifact")
    assert read.evidence_kind == "declared_metadata"
    assert "staging storage credential" in write.auth_inputs
    assert "ODBC SQL login" not in read.auth_inputs
    assert "ODBC SQL login" not in write.auth_inputs
    assert not ddl.auth_inputs and not ddl.missing_dependencies


def test_fabric_sql_ddl_needs_sql_plugin_but_no_odbc_driver(monkeypatch):
    fabric_entries = [
        ep
        for ep in metadata.entry_points(group="shape.sinks")
        if ep.dist is not None and ep.dist.name == "sqllocks-shape-fabric"
    ]
    if not fabric_entries:
        return
    host = PluginHost(entry_points=lambda: fabric_entries)
    installed = metadata.distribution

    def without_sql(name):
        if name in {"sqllocks-shape-sqlserver", "pyodbc", "adlfs"}:
            raise metadata.PackageNotFoundError(name)
        return installed(name)

    monkeypatch.setattr(metadata, "distribution", without_sql)
    for platform, name in (
        ("sql-server", "sqlserver"),
        ("fabric-warehouse", "warehouse"),
        ("azure-synapse", "synapse"),
    ):
        (adapter,) = shape.engine_capabilities(
            platform=platform, operation="schema_artifact", adapter=name, host=host
        )
        (ddl,) = (op for op in adapter.operations if op.name == "schema_artifact")
        (write,) = (op for op in adapter.operations if op.name == "write_rows")
        assert ddl.missing_dependencies == ("sqllocks-shape-sqlserver",)
        required = ("sqllocks-shape-sqlserver", "pyodbc")
        if name in {"warehouse", "synapse"}:
            required += ("adlfs",)
        assert write.missing_dependencies == required


def test_onelake_reports_availability_for_each_backing_route(monkeypatch):
    host = PluginHost()
    if host.record("shape.sources", "onelake") is None:
        return

    installed = metadata.distribution
    absent = {"deltalake", "adlfs"}

    def with_selected_backing(name):
        if name in absent:
            raise metadata.PackageNotFoundError(name)
        if name in {"deltalake", "adlfs"}:
            return object()
        return installed(name)

    monkeypatch.setattr(metadata, "distribution", with_selected_backing)

    def discover():
        (adapter,) = shape.engine_capabilities(
            platform="fabric-lakehouse", operation="read_table", adapter="onelake", host=host
        )
        return adapter

    unavailable = discover()
    assert unavailable.availability == "missing_dependencies"
    assert {o.name: o.missing_dependencies for o in unavailable.dependency_options} == {
        "Tables": ("deltalake",),
        "Files": ("adlfs",),
    }
    absent.remove("deltalake")
    partial = discover()
    assert partial.availability == "conditional"
    assert {o.name: o.missing_dependencies for o in partial.dependency_options} == {
        "Tables": (),
        "Files": ("adlfs",),
    }
    assert all(op.dependency_options == partial.dependency_options for op in partial.operations)
    absent.clear()
    assert discover().availability == "dependencies_present"


def test_json_and_xml_profile_the_arrow_table_from_the_selected_source(tmp_path):
    host = PluginHost(entry_points=lambda: [])
    register_builtins(host)
    for name, content, options in (
        ("json", '[{"id": 7}]', {}),
        ("xml", "<items><item><id>7</id></item></items>", {"record": "//item"}),
    ):
        path = tmp_path / f"items.{name}"
        path.write_text(content, encoding="utf-8")
        (adapter,) = shape.engine_capabilities(
            platform=name, operation="profile", adapter=name, host=host
        )
        (operation,) = (op for op in adapter.operations if op.name == "profile")
        assert operation.entry_point == "shape.profile"
        assert "Arrow table" in operation.notes

        source = host.get(adapter.group, adapter.name)
        uri = path.as_uri()
        table = pa.Table.from_batches(source.read(uri, **options), source.schema(uri, **options))
        profile = shape.profile(table)
        assert profile.tables[profile.name]["row_count"] == 1


def test_ipc_stream_profile_uses_the_selected_adapter(tmp_path):
    host = PluginHost(entry_points=lambda: [])
    register_builtins(host)
    path = tmp_path / "items.ipc"
    rows = pa.table({"id": [7]})
    with path.open("wb") as handle, pa.ipc.new_stream(handle, rows.schema) as writer:
        writer.write_table(rows)

    (adapter,) = shape.engine_capabilities(
        platform="arrow-ipc", operation="profile", adapter="ipc", host=host
    )
    (operation,) = (op for op in adapter.operations if op.name == "profile")
    assert "Arrow table" in operation.notes
    source = host.get(adapter.group, adapter.name)
    table = pa.Table.from_batches(source.read(str(path)), source.schema(str(path)))
    profile = shape.profile(table)
    assert profile.tables[profile.name]["row_count"] == 1


def test_iceberg_local_catalog_requires_sqlalchemy(monkeypatch):
    host = PluginHost(entry_points=lambda: [])
    register_builtins(host)
    installed = metadata.distribution

    def installed_without_local_catalog(name):
        if name == "sqlalchemy":
            raise metadata.PackageNotFoundError(name)
        if name == "pyiceberg":
            return object()
        return installed(name)

    monkeypatch.setattr(metadata, "distribution", installed_without_local_catalog)
    for operation in ("read_table", "write_rows", "apply_schema"):
        (adapter,) = shape.engine_capabilities(
            platform="iceberg", operation=operation, adapter="iceberg", host=host
        )
        assert adapter.availability == "conditional"
        (selected,) = (op for op in adapter.operations if op.name == operation)
        assert {
            route.name: route.missing_dependencies for route in selected.dependency_options
        } == {
            "iceberg": (),
            "iceberg+file": ("sqlalchemy",),
        }


def test_cloud_read_live_qualification_is_reported_per_operation(tmp_path, monkeypatch):
    dist_info = tmp_path / "sqllocks_shape_databases-0.dist-info"
    dist_info.mkdir()
    (dist_info / "METADATA").write_text("Name: sqllocks-shape-databases\n", encoding="utf-8")
    (dist_info / "entry_points.txt").write_text(
        "[shape.sources]\nsnowflake = fixture:SnowflakeSource\n"
        "databricks = fixture:DatabricksSource\n"
        "[shape.sinks]\nsnowflake = fixture:SnowflakeSink\n"
        "databricks = fixture:DatabricksSink\n",
        encoding="utf-8",
    )
    dist = metadata.PathDistribution(dist_info)
    host = PluginHost(entry_points=lambda: dist.entry_points)
    installed = metadata.distribution

    def without_cloud_drivers(name):
        if name in {"snowflake-connector-python", "databricks-sql-connector"}:
            raise metadata.PackageNotFoundError(name)
        return installed(name)

    monkeypatch.setattr(metadata, "distribution", without_cloud_drivers)
    for platform in ("snowflake", "databricks"):
        (source,) = shape.engine_capabilities(platform=platform, operation="read_table", host=host)
        assert {op.name for op in source.operations} == {
            "read_table",
            "read_schema",
            "read_catalog",
            "profile",
        }
        assert source.availability == "missing_dependencies"
        assert all(op.live_validation == "pending" for op in source.operations)
        (sink,) = shape.engine_capabilities(platform=platform, operation="write_rows", host=host)
        assert all(op.live_validation is None for op in sink.operations)
