"""Registered Fabric batch sinks use the normal target resolver."""

from io import BytesIO

import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from shape_fabric.testing import FakeKusto, FakeSqlServer, MemoryFS, sample_batch

import shape
from shape.errors import ShapeError
from shape.generation.output import TargetOptions, preflight
from shape.io.targets import confirm_remote_targets, sink_for_target
from shape.plugins.host import default_host
from shape.streaming.emit.sinks import open_sink

FILES = "onelake://Analytics/Sales/Files/landing"
ABFSS = "abfss://Analytics@onelake.dfs.fabric.microsoft.com/Sales.Lakehouse/Files/landing"
TABLES = "onelake://Analytics/Sales/Tables/customer"
SQL = "sql-database://example.invalid/db"
KQL = "eventhouse://kql.example.test/db?tls=false"


def test_installed_routes_preserve_existing_sinks_and_emitters():
    for target, name in (
        (FILES, "lakehouse"),
        (ABFSS, "abfss"),
        ("delta+" + ABFSS.replace("/Files/landing", "/Tables"), "delta"),
        (SQL, "sql-database"),
        (KQL, "eventhouse"),
        ("mssql://example.invalid/db", "sqlserver"),
    ):
        assert sink_for_target(target)[0] == name
    emitter = default_host().get("shape.emitters", "eventhouse")
    assert emitter is not sink_for_target(KQL)[1]
    assert open_sink(KQL, dry=True).kind == "emitter"


@pytest.mark.parametrize(
    "uri", [TABLES, "onelake://Analytics/Sales", "onelake://Analytics/Sales/Files"]
)
def test_onelake_requires_concrete_files_destination(uri):
    with pytest.raises(ShapeError, match="Files/"):
        sink_for_target(uri)


def test_registered_files_sink_writes_empty_typed_parquet_and_rows():
    _, sink = sink_for_target(FILES)
    fs = MemoryFS()
    batch = sample_batch()
    assert sink.write(FILES, "empty", (), schema=batch.schema, filesystem=fs) == 0
    assert sink.write(FILES, "customer", [batch], filesystem=fs) == batch.num_rows
    folder = "Analytics/Sales.Lakehouse/Files/landing"
    empty = pq.read_table(BytesIO(fs.files[f"{folder}/empty/part-0001.parquet"]))
    assert empty.schema.equals(batch.schema) and empty.num_rows == 0
    full = pq.read_table(BytesIO(fs.files[f"{folder}/customer/part-0001.parquet"]))
    assert full.to_pylist() == batch.to_pylist()

    with pytest.raises(ShapeError, match="directory"):
        sink.write(FILES, "customer", [batch], filesystem=fs, directory=TABLES)


def test_registered_sql_sink_empty_schema_and_rows():
    _, sink = sink_for_target(SQL)
    server = FakeSqlServer()
    connection = server.connect("injected")
    batch = sample_batch()
    assert sink.write(SQL, "customer", (), schema=batch.schema, connection=connection) == 0
    assert (
        sink.write(SQL, "customer", [batch], write_mode="append", connection=connection)
        == batch.num_rows
    )
    assert len(server.rows("dbo", "customer")) == batch.num_rows


def test_registered_eventhouse_batch_uses_plain_columns_and_empty_schema(monkeypatch):
    import shape_fabric.eventhouse_writer as writer

    service = FakeKusto()
    monkeypatch.setattr(writer, "urllib_transport", service, raising=False)
    monkeypatch.setattr("shape_fabric.kusto.urllib_transport", service)
    _, sink = sink_for_target(KQL)
    batch = sample_batch()
    assert sink.write(KQL, "empty", (), schema=batch.schema) == 0
    assert sink.write(KQL, "customer", [batch]) == batch.num_rows
    assert service.by_table["customer"] == batch.to_pylist()


def test_batch_options_and_confirmation_are_checked_before_writing(monkeypatch):
    monkeypatch.delenv("SHAPE_CONFIRM_REMOTE", raising=False)
    for target in (FILES, SQL, KQL):
        with pytest.raises(ShapeError, match="confirmation"):
            confirm_remote_targets([target])
    assert confirm_remote_targets([FILES, SQL, KQL], confirm=True)

    for target, extra in (
        (FILES, {"lakehouse": {"format": "unknown"}}),
        (SQL, {"sql-database": {"wrong_option": True}}),
        (KQL, {"eventhouse": {"max_request_bytes": -1}}),
    ):
        with pytest.raises((ShapeError, ValueError)):
            preflight(
                [(target, *sink_for_target(target))], TargetOptions(extra=extra), None, ["customer"]
            )


def test_invalid_targets_do_not_expose_credentials():
    for target in (
        "sql-database://user:example-secret@example.invalid/db",
        "eventhouse://user:example-secret@kql.example.test/db",
        "onelake://workspace:example-secret/Sales/Tables/customer",
    ):
        with pytest.raises(ShapeError) as raised:
            sink_for_target(target)
        assert "example-secret" not in str(raised.value)


@pytest.mark.parametrize(
    "platform,name",
    [
        ("fabric-sql-database", "sql-database"),
        ("fabric-lakehouse", "lakehouse"),
        ("eventhouse", "eventhouse"),
    ],
)
def test_registered_batch_capabilities_report_write_behavior(platform, name):
    (cap,) = shape.engine_capabilities(platform=platform, operation="write_rows", adapter=name)
    (write,) = (op for op in cap.operations if op.name == "write_rows")
    assert cap.group == "shape.sinks"
    assert write.auth_inputs and write.write_modes and write.partial_write
