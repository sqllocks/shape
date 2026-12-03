"""Read-back through a real Eventhouse; requires explicitly named live settings."""

import os
import time
import uuid

import pyarrow as pa
import pytest
from shape_fabric import EventhouseEmitter, EventhouseWriter
from shape_fabric.eventhouse import parse_uri, token_source
from shape_fabric.eventhouse_source import EventhouseSource
from shape_fabric.kusto import KustoClient, q

from shape.io.targets import sink_for_target
from shape.streaming.emit.formats import with_event_fields

pytestmark = pytest.mark.live


def test_live_eventhouse_source_readback():
    for setting in ("FABRIC_EVENTHOUSE_URI", "FABRIC_EVENTHOUSE_TOKEN"):
        assert os.environ.get(setting), f"{setting} is not set (live tests need it)"
    base = os.environ["FABRIC_EVENTHOUSE_URI"].rstrip("/")
    token = os.environ["FABRIC_EVENTHOUSE_TOKEN"]
    table = f"shape_read_{uuid.uuid4().hex[:8]}"
    copy = f"{table}_copy"
    emitter = EventhouseEmitter()
    batch = with_event_fields(pa.RecordBatch.from_pydict({"x": [1, 2]}), table, 0)
    target = parse_uri(base)
    client = KustoClient(target.kusto, token_source(target.kusto, token))
    reader = EventhouseSource()
    try:
        emitter.emit(f"{base}/{table}", [batch], token=token)
        deadline = time.monotonic() + 120
        while True:
            tables, _ = reader.profile_tables(
                f"{base}?table={table}&dedupe=true", token=token, sample_rows=0
            )
            if tables[table].num_rows == 2 or time.monotonic() >= deadline:
                break
            time.sleep(1)
        assert tables[table].column_names == ["x"]
        assert tables[table].num_rows == 2

        (declared,) = reader.read_catalog(f"{base}?table={table}", token=token).tables
        _, sink = sink_for_target(base)
        artifact = sink.ddl(
            base, copy, declared.schema, docstring="Schema qualification", folder="Shape validation"
        )
        client.mgmt(artifact)
        (created,) = reader.read_catalog(f"{base}?table={copy}", token=token).tables
        assert created.schema.equals(declared.schema, check_metadata=True)
        assert created.docstring == "Schema qualification"
        assert created.folder == "Shape validation"

        writer = EventhouseWriter(base, token=token)
        assert writer.write_table(copy, [batch], write_mode="append") == 2
        deadline = time.monotonic() + 120
        while writer.row_count(copy) < 2 and time.monotonic() < deadline:
            time.sleep(1)
        batches = list(
            reader.read(f"{base}?table={copy}", token=token, sample_rows=0, batch_size=1)
        )
        assert sorted(row["x"] for batch in batches for row in batch.to_pylist()) == [1, 2]
    finally:
        try:
            client.mgmt(f".drop table {q(copy)} ifexists")
        finally:
            client.mgmt(f".drop table {q(table)} ifexists")
            emitter.close()
