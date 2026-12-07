"""Owner-run R1 qualification using disposable tables and separate identities."""

from __future__ import annotations

import datetime as dt
import json
import os
import uuid
from contextlib import ExitStack, contextmanager
from decimal import Decimal
from importlib.metadata import version
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

import pyarrow as pa
import pytest
from shape_databases import _sql

import shape
from shape.artifact.io import ArtifactNotVerifiedWarning
from shape.errors import ShapeError
from shape.plugins.host import default_host
from shape.profile.reference.sources import source_options

pytestmark = pytest.mark.live

_AUTH = {
    "password": {"password": "PASSWORD"},
    "key_pair": {"private_key": "PRIVATE_KEY"},
    "token": {"token": "TOKEN"},
    "oauth": {"client_id": "CLIENT_ID", "client_secret": "CLIENT_SECRET"},
}
_DRIVERS = {
    "snowflake": "snowflake-connector-python",
    "databricks": "databricks-sql-connector",
}
_ROWS = 12
_CAP = 8
_AMOUNT = Decimal("12345678901234567890123456789.123456789")
_LOCAL = dt.datetime(2024, 1, 2, 3, 4, 5, 123456)
_UTC = _LOCAL.replace(tzinfo=dt.timezone(dt.timedelta(hours=9))).astimezone(dt.UTC)


def _settings(platform, principal, mode):
    prefix = f"SHAPE_R1_{platform.upper()}_{principal.upper()}"
    requested = {name: f"{prefix}_{suffix}" for name, suffix in _AUTH[mode].items()}
    missing = [key for key in [f"{prefix}_URI", *requested.values()] if not os.environ.get(key)]
    if missing:
        pytest.skip("R1 qualification needs " + ", ".join(missing))
    options = {
        name: os.environ[key] if name in {"private_key", "client_id"} else f"env://{key}"
        for name, key in requested.items()
    }
    passphrase = f"{prefix}_PRIVATE_KEY_PASSPHRASE"
    if mode == "key_pair" and os.environ.get(passphrase):
        options["private_key_passphrase"] = f"env://{passphrase}"
    return os.environ[f"{prefix}_URI"], options


def _table_uri(uri, table):
    parts = urlsplit(uri)
    query = parse_qsl(parts.query, keep_blank_values=True)
    assert "table" not in dict(query), "qualification URIs must select a schema"
    return urlunsplit(parts._replace(query=urlencode([*query, ("table", table)])))


def _scope(target, platform):
    params = target.params
    assert params.get("schema"), "qualification requires an explicit disposable schema"
    if platform == "snowflake":
        assert target.database and params.get("warehouse") and params.get("role")
        return target.host, target.database, params["schema"], params["warehouse"]
    assert params.get("catalog"), "qualification requires an explicit Unity Catalog catalog"
    return target.host, params["http_path"], params["catalog"], params["schema"]


@contextmanager
def _cursor(sink, uri, options, table):
    plan = sink.plan(uri, table, options)
    conn = sink._open(plan, "R1 qualification", [plan.secret, *plan.secrets], None)
    try:
        cur = conn.cursor()
        try:
            yield conn, cur
        finally:
            cur.close()
    finally:
        conn.close()


def _principal(sink, settings, table):
    with _cursor(sink, *settings, table) as (_, cur):
        cur.execute("SELECT CURRENT_USER()")
        return str(cur.fetchone()[0]).casefold()


def _fixture_sql(platform, schema, parent, items):
    table = _sql.qualified(schema, items, platform)
    parent_table = _sql.qualified(schema, parent, platform)
    key, ref, amount, local, instant, day, payload = [
        _sql.quote(column, platform)
        for column in ("Item_Id", "Parent_Id", "Amount", "Local_At", "UTC_At", "Day", "Payload")
    ]
    snowflake = platform == "snowflake"
    integer = "NUMBER(9,0)" if snowflake else "INT"
    instant_type = "TIMESTAMP_TZ" if snowflake else "TIMESTAMP"
    payload_type = "VARIANT" if snowflake else "STRUCT<a:ARRAY<INT>>"
    nested = (
        """PARSE_JSON('{"a":[1,null]}')"""
        if snowflake
        else ("named_struct('a', array(1, CAST(NULL AS INT)))")
    )
    using = "" if snowflake else " USING DELTA"
    fk_name = _sql.quote(f"{items}_fk", platform)
    # All interpolated identifiers are quoted and all row values are synthetic test constants.
    statements = [
        (parent, f"CREATE TABLE {parent_table} ({ref} {integer} NOT NULL PRIMARY KEY){using}"),
        (None, f"INSERT INTO {parent_table} VALUES (1)"),
        (
            items,
            f"CREATE TABLE {table} ("
            f"{key} {integer} NOT NULL PRIMARY KEY, {ref} {integer} NOT NULL, "
            f"{amount} DECIMAL(38,9), {local} TIMESTAMP_NTZ, {instant} {instant_type}, "
            f"{day} DATE, {payload} {payload_type}, CONSTRAINT {fk_name} "
            f"FOREIGN KEY ({ref}) REFERENCES {parent_table} ({ref})){using}",
        ),
        (
            None,
            f"INSERT INTO {table} "  # nosec B608
            f"SELECT n, 1, CASE WHEN n = 2 THEN NULL ELSE CAST('{_AMOUNT}' AS DECIMAL(38,9)) END, "
            "CAST('2024-01-02 03:04:05.123456' AS TIMESTAMP_NTZ), "
            f"CAST('2024-01-02 03:04:05.123456+09:00' AS {instant_type}), DATE '2024-01-02', "
            f"CASE WHEN n = 2 THEN NULL ELSE {nested} END FROM (VALUES "
            + ", ".join(f"({row})" for row in range(1, _ROWS + 1))
            + ") AS fixture(n)",
        ),
    ]
    if not snowflake:
        statements += [
            (None, f"ANALYZE TABLE {parent_table} COMPUTE STATISTICS"),
            (None, f"ANALYZE TABLE {table} COMPUTE STATISTICS"),
        ]
    return statements


@contextmanager
def _populated(sink, writer, platform, schema, parent, items):
    with _cursor(sink, *writer, items) as (conn, cur), ExitStack() as cleanup:
        try:
            for created_table, sql in _fixture_sql(platform, schema, parent, items):
                cur.execute(sql)
                if created_table is not None:
                    cleanup.callback(_drop_fixture, cur, platform, schema, created_table)
            conn.commit()
            yield
        finally:
            # Roll back any incomplete Snowflake DML before dropping dependent tables.
            conn.rollback()


def _drop_fixture(cur, platform, schema, table):
    cur.execute(_sql.drop_table_sql(schema, table, platform))
    marker = "%s" if platform == "snowflake" else "?"
    cur.execute(
        "SELECT COUNT(*) FROM information_schema.tables "
        f"WHERE table_schema = {marker} AND table_name = {marker}",
        (schema, table),
    )
    assert cur.fetchone()[0] == 0, f"qualification fixture {table} still exists"


def _verify_table(source, platform, uri, options):
    schema = source.schema(uri, **options)
    batches = list(source.read(uri, batch_size=3, **options))
    assert batches and all(batch.schema == schema and batch.num_rows <= 3 for batch in batches)
    assert schema.field("Item_Id").type == pa.int32()
    assert schema.field("Amount").type == pa.decimal128(38, 9)
    assert schema.field("Local_At").type == pa.timestamp("us")
    assert schema.field("UTC_At").type == pa.timestamp("us", "UTC")
    assert schema.field("Day").type == pa.date32()
    assert schema.field("Amount").nullable and not schema.field("Item_Id").nullable
    rows = pa.Table.from_batches(batches).sort_by("Item_Id").to_pylist()
    assert [row["Item_Id"] for row in rows] == list(range(1, _ROWS + 1))
    assert all(row["Local_At"] == _LOCAL and row["UTC_At"] == _UTC for row in rows)
    assert all(row["Day"] == _LOCAL.date() for row in rows)
    assert rows[1]["Amount"] is None and rows[1]["Payload"] is None
    first = rows[0]
    assert first["Amount"] == _AMOUNT
    payload = json.loads(first["Payload"]) if platform == "snowflake" else first["Payload"]
    assert payload == {"a": [1, None]}
    return {
        field.name: {"arrow_type": str(field.type), "nullable": field.nullable} for field in schema
    }


def _verified_profiles(source, reader, items, parent, path):
    uri, options = reader
    catalog = source.profile_database(uri, tables=[parent, items], sample_rows=0, **options)
    item = catalog.tables[items]
    assert item["row_count"] == _ROWS and item["sampled_rows"] == 0
    assert catalog.tables[parent]["row_count"] == 1
    assert item["primary_key"] == ["Item_Id"]
    assert item["columns"]["Amount"]["null_rate"] is None
    relations = catalog.to_dict()["relationships"]
    assert len(relations) == 1
    relation = relations[0]
    assert relation["evidence"] == "declared"
    assert (relation["parent"], relation["child"]) == (parent, items)
    assert relation["child_columns"] == relation["parent_columns"] == ["Parent_Id"]

    with source_options(**options):
        profile = shape.profile(_table_uri(uri, items), sample_rows=_CAP, name="r1_cloud_read")
    sampled = profile.tables[items]
    assert (sampled["row_count"], sampled["sampled_rows"]) == (_ROWS, _CAP)
    shape.save(profile, path)
    with pytest.warns(ArtifactNotVerifiedWarning):
        persisted = shape.load(path)
    assert persisted.tables[items]["sampling"]["sampled_rows"] == _CAP
    assert persisted.tables[items]["primary_key"] == ["Item_Id"]
    return sampled["sampled_rows"]


@pytest.mark.parametrize(
    ("platform", "mode"),
    [
        ("snowflake", "password"),
        ("snowflake", "key_pair"),
        ("databricks", "token"),
        ("databricks", "oauth"),
    ],
)
def test_r1_cloud_reads(platform, mode, tmp_path):
    writer, reader, denied = (
        _settings(platform, principal, mode) for principal in ("writer", "reader", "denied")
    )
    receipt_dir = os.environ.get("SHAPE_R1_RECEIPT_DIR")
    if not receipt_dir:
        pytest.skip("R1 qualification needs SHAPE_R1_RECEIPT_DIR")
    connector = version(_DRIVERS[platform])
    host = default_host()
    source = host.get("shape.sources", platform)
    sink = host.get("shape.sinks", platform)
    targets = [sink.parse_target(uri) for uri, _ in (writer, reader, denied)]
    assert (
        _scope(targets[0], platform) == _scope(targets[1], platform) == _scope(targets[2], platform)
    )
    schema = targets[0].params["schema"]
    run = uuid.uuid4().hex[:10]
    parent, items = f"shape_r1_{run}_parent", f"shape_r1_{run}_items"
    principals = {_principal(sink, settings, items) for settings in (writer, reader, denied)}
    assert len(principals) == 3, "qualification requires three distinct identities"
    with _populated(sink, writer, platform, schema, parent, items):
        fields = _verify_table(source, platform, _table_uri(reader[0], items), reader[1])
        sampled = _verified_profiles(source, reader, items, parent, tmp_path / "reader.shape")
        with pytest.raises(ShapeError):
            list(source.read(_table_uri(denied[0], items), **denied[1]))
    receipt = {
        "platform": platform,
        "authentication": mode,
        "connector_version": connector,
        "schema": fields,
        "rows_read": _ROWS,
        "catalog_rows": _ROWS,
        "catalog_only_sampled_rows": 0,
        "sample_cap": _CAP,
        "sampled_rows": sampled,
        "declared_primary_key": True,
        "declared_foreign_key": True,
        "profile_reopened": True,
        "reader_allowed": True,
        "separate_identity_denied": True,
        "fixture_removed": True,
    }
    destination = Path(receipt_dir)
    destination.mkdir(parents=True, exist_ok=True)
    (destination / f"{platform}-{mode}.json").write_text(
        json.dumps(receipt, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
