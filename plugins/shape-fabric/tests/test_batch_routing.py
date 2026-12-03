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
    batch = pa.record_batch({"id": [1, 2], "name": ["one", "two"]})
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


def test_registered_eventhouse_batch_uses_plain_columns_and_empty_schema():
    service = FakeKusto()
    _, sink = sink_for_target(KQL)
    batch = pa.record_batch({"id": [1, 2], "name": ["one", "two"]})
    assert sink.write(KQL, "empty", (), schema=batch.schema, transport=service) == 0
    assert sink.write(KQL, "customer", [batch], transport=service) == batch.num_rows
    assert service.tables["empty"] == ["id", "name"]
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


def test_batch_cli_keeps_eventhouse_emission_and_reaches_registered_file_sink(monkeypatch):
    from shape.cli import main

    fs = MemoryFS()
    monkeypatch.setattr(
        "shape_fabric._storage.Storage._remote", (lambda self, path: (fs, path.split("/", 3)[-1]))
    )
    assert main(["generate", "retail", "--scale", "small", "--to", FILES]) == 2
    assert not fs.files
    assert main(["generate", "retail", "--scale", "small", "--to", FILES, "--yes"]) == 0
    assert any(name.endswith("/customer/part-0001.parquet") for name in fs.files)
    argv = ["emit", "retail", "--sink", KQL, "--dry-run"]
    assert main(argv) == 0


def test_eventhouse_emit_preserves_explicit_authentication(monkeypatch, tmp_path):
    from shape.cli import main

    service = FakeKusto()
    token = "explicit-test-token"

    class Credential:
        def get_token(self, scope):
            assert scope == "https://kql.example.test/.default"
            return type("AccessToken", (), {"token": token})()

    monkeypatch.delenv("SHAPE_EVENTHOUSE_TOKEN", raising=False)
    monkeypatch.setattr("shape.cli.auth.make_credential", lambda settings: Credential())
    monkeypatch.setattr("shape_fabric.kusto.urllib_transport", service)
    monkeypatch.chdir(tmp_path)
    assert (
        main(
            [
                "emit",
                "retail",
                "--table",
                "customer",
                "--max-events",
                "1",
                "--sink",
                "eventhouse://kql.example.test/db",
                "--auth",
                "cli",
                "--yes",
            ]
        )
        == 0
    )
    assert service.rows[0]["_shape_table"] == "customer"
    assert service.auth and set(service.auth) == {f"Bearer {token}"}


def test_eventhouse_reports_accepted_requests_and_masks_token():
    service = FakeKusto()
    token = "example-private-token"
    batch = pa.record_batch({"id": [1, 2]})

    def transport(method, url, headers, body, timeout):
        if "/ingest/" in url and service.requests:
            return 400, {}, f"refused {token}".encode()
        return service(method, url, headers, body, timeout)

    uri = "eventhouse://kql.example.test/db"
    _, sink = sink_for_target(uri)
    with pytest.raises(ShapeError, match="after 1 accepted request") as raised:
        sink.write(uri, "customer", [batch], token=token, transport=transport, max_request_bytes=9)
    assert token not in str(raised.value)
    assert token not in str(raised.value.__cause__)
    assert service.by_table["customer"] == [{"id": 1}]


@pytest.mark.parametrize("target", [FILES, KQL])
def test_batch_preflight_refuses_colliding_table_destinations(target):
    _, sink = sink_for_target(target)
    options = {"directory": FILES} if target == FILES else {"kql_table": "one"}
    with pytest.raises(ShapeError, match="multiple input tables select the same"):
        sink.preflight(target, {"customer": options, "order": options})


def test_sql_database_uses_the_prepared_transaction():
    from shape.generation.write_constraints import _PREPARED_CONSTRAINTS, _PreparedTransaction

    _, sink = sink_for_target(SQL)
    server = FakeSqlServer()
    connection = server.connect("injected")
    batch = pa.record_batch({"id": [1, 2]})
    assert sink.write(SQL, "customer", (), schema=batch.schema, connection=connection) == 0
    transaction = _PreparedTransaction(connection, owns_connection=False)
    try:
        assert (
            sink.write(
                SQL,
                "customer",
                [batch],
                connection=connection,
                write_mode="replace",
                prepared_constraints=_PREPARED_CONSTRAINTS,
                _constraint_transaction=transaction,
            )
            == batch.num_rows
        )
        transaction.finish(True)
    finally:
        transaction.finish(False)
    assert server.rows("dbo", "customer") == [(1,), (2,)]


@pytest.mark.parametrize("dry", [False, True])
def test_emit_rejects_the_batch_only_onelake_route(dry):
    with pytest.raises(ShapeError, match="abfss://"):
        open_sink(FILES, dry=dry)
