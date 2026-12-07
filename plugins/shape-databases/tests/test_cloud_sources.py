"""Cloud source catalog/type acceptance, without a cloud account."""

import json
from decimal import Decimal

import pyarrow as pa
import pytest

from shape.errors import ShapeError


def cloud_arrow_type(*args):
    # Import when the case executes so the main-baseline run records every refusal,
    # transport and catalog case rather than ending during collection.
    from shape_databases.cloud_sources import cloud_arrow_type as resolve

    return resolve(*args)


@pytest.mark.parametrize(
    ("precision", "expected"),
    [
        (1, pa.int8()),
        (2, pa.int8()),
        (3, pa.int16()),
        (4, pa.int16()),
        (5, pa.int32()),
        (9, pa.int32()),
        (10, pa.int64()),
        (18, pa.int64()),
        (19, pa.decimal128(19, 0)),
        (38, pa.decimal128(38, 0)),
    ],
)
def test_snowflake_integer_digits(precision, expected):
    assert cloud_arrow_type("snowflake", "NUMBER", precision, 0) == expected
    # The complete signed p-digit range fits, including the negative endpoint.
    pa.array([-(10**precision - 1), 10**precision - 1], type=expected)


@pytest.mark.parametrize(
    ("dialect", "kind", "expected"),
    [
        ("snowflake", "FLOAT", pa.float64()),
        ("snowflake", "TIMESTAMP_NTZ", pa.timestamp("us")),
        ("snowflake", "TIMESTAMP_TZ", pa.timestamp("us", "UTC")),
        ("snowflake", "TIMESTAMP_LTZ", pa.timestamp("us", "UTC")),
        ("databricks", "TINYINT", pa.int8()),
        ("databricks", "SMALLINT", pa.int16()),
        ("databricks", "INT", pa.int32()),
        ("databricks", "BIGINT", pa.int64()),
        ("databricks", "TIMESTAMP", pa.timestamp("us", "UTC")),
        ("databricks", "TIMESTAMP_NTZ", pa.timestamp("us")),
    ],
)
def test_cloud_type_widths_and_zones(dialect, kind, expected):
    assert cloud_arrow_type(dialect, kind) == expected


@pytest.mark.parametrize("dialect", ["snowflake", "databricks"])
def test_decimal_scale_and_precision(dialect):
    dtype = cloud_arrow_type(dialect, "DECIMAL", 38, 9)
    assert dtype == pa.decimal128(38, 9)
    assert pa.array([Decimal("-123456789.123456789")], type=dtype)[0].as_py() == Decimal(
        "-123456789.123456789"
    )
    for precision, scale in [(0, 0), (39, 0), (5, 6), (5, -1)]:
        with pytest.raises(ValueError):
            cloud_arrow_type(dialect, "DECIMAL", precision, scale)


@pytest.mark.parametrize(
    "dialect,types",
    [
        ("snowflake", ["VARIANT", "ARRAY", "OBJECT"]),
        ("databricks", ["ARRAY<INT>", "STRUCT<a:INT>", "MAP<STRING,INT>"]),
    ],
)
def test_nested_catalog_types_are_json_text(dialect, types):
    for kind in types:
        assert cloud_arrow_type(dialect, kind) == pa.string()


def cloud_fixture(dialect):
    from shape_databases.cloud_readers import DatabricksSource, SnowflakeSource
    from shape_databases.testing import FakeDatabricks, FakeSnowflake

    snow = dialect == "snowflake"
    server = FakeSnowflake() if snow else FakeDatabricks()
    source = (
        SnowflakeSource(connect=server.connect)
        if snow
        else DatabricksSource(connect=server.connect)
    )
    uri = (
        "snowflake://user@account/db/PUBLIC?warehouse=WH"
        if snow
        else "databricks://host/sql/1.0/warehouses/id?catalog=main&schema=demo"
    )
    schema = "PUBLIC" if snow else "demo"
    marker = "%s" if snow else "?"
    columns = (
        "SELECT column_name, "
        + ("data_type" if snow else "full_data_type")
        + ", is_nullable, numeric_precision, numeric_scale FROM "
        "information_schema.columns WHERE table_schema="
        + marker
        + " AND table_name="
        + marker
        + " ORDER BY ordinal_position"
    )
    server.catalog_answers[columns] = (
        ["column_name", "data_type", "is_nullable", "numeric_precision", "numeric_scale"],
        [("id", "NUMBER" if snow else "INT", "NO", 9, 0)],
    )
    if snow:
        server.catalog_answers[
            "SELECT table_name, COALESCE(row_count,0) FROM information_schema.tables WHERE "
            "table_schema=%s AND table_type='BASE TABLE' ORDER BY table_name"
        ] = (["table_name", "row_count"], [("items", 10000)])
        server.catalog_answers['SHOW PRIMARY KEYS IN TABLE "PUBLIC"."items"'] = (
            ["column_name", "key_sequence"],
            [("id", 1)],
        )
        server.catalog_answers['SHOW IMPORTED KEYS IN TABLE "PUBLIC"."items"'] = (
            ["fk_name", "pk_table_name", "pk_column_name", "fk_column_name", "key_sequence"],
            [],
        )
        server.catalog_answers["SELECT CURRENT_WAREHOUSE()"] = (["warehouse"], [("WH",)])
    else:
        server.catalog_answers[
            "SELECT table_name FROM information_schema.tables WHERE table_schema=? AND "
            "table_type IN ('MANAGED','EXTERNAL','MANAGED_SHALLOW_CLONE',"
            "'EXTERNAL_SHALLOW_CLONE') ORDER BY table_name"
        ] = (["table_name"], [("items",)])
        server.catalog_answers["DESCRIBE TABLE EXTENDED `demo`.`items`"] = (
            ["col_name", "data_type"],
            [("Statistics", "40000 bytes, 10000 rows")],
        )
        server.catalog_answers[
            "SELECT k.column_name FROM information_schema.table_constraints t JOIN "
            "information_schema.key_column_usage k USING (constraint_catalog, "
            "constraint_schema, constraint_name) "
            "WHERE t.table_schema=? AND t.table_name=? AND t.constraint_type='PRIMARY KEY' "
            "ORDER BY k.ordinal_position"
        ] = (["column_name"], [("id",)])
        server.catalog_answers[
            "SELECT fk.constraint_name, pk.table_name, pk.column_name, fk.column_name "
            "FROM information_schema.referential_constraints r JOIN "
            "information_schema.key_column_usage fk "
            "ON r.constraint_catalog=fk.constraint_catalog AND "
            "r.constraint_schema=fk.constraint_schema "
            "AND r.constraint_name=fk.constraint_name JOIN information_schema.key_column_usage pk "
            "ON r.unique_constraint_catalog=pk.constraint_catalog AND "
            "r.unique_constraint_schema=pk.constraint_schema "
            "AND r.unique_constraint_name=pk.constraint_name AND "
            "fk.position_in_unique_constraint=pk.ordinal_position "
            "WHERE fk.table_schema=? AND fk.table_name=? ORDER BY "
            "fk.constraint_name,fk.ordinal_position"
        ] = (["constraint_name", "table_name", "column_name", "column_name"], [])
    fields = pa.schema(
        [
            pa.field(
                "id",
                pa.int32(),
                nullable=False,
                metadata={b"shape.sql_type": b"NUMBER" if snow else b"INT"},
            )
        ]
    )
    query = source._select(schema, "items", fields)
    table = pa.table({"id": pa.array([1, 2], type=pa.int32())})
    server.arrow_results[query] = table
    server.arrow_results[
        query + (" TABLESAMPLE (0.04) LIMIT 2" if snow else " TABLESAMPLE (0.04 PERCENT) LIMIT 2")
    ] = table
    return source, server, uri, schema, fields


@pytest.mark.parametrize("dialect", ["snowflake", "databricks"])
def test_read_uses_connector_arrow_and_declared_schema(dialect):
    source, server, uri, _, _ = cloud_fixture(dialect)
    batches = list(source.read(uri + "&table=items", batch_size=1))
    assert [b.num_rows for b in batches] == [1, 1]
    assert batches[0].schema.field("id").type == pa.int32()
    assert batches[0].schema.field("id").nullable is False
    fetch = "fetch_arrow_batches" if dialect == "snowflake" else "fetchmany_arrow"
    assert any(event[0] == fetch for event in server.events)
    assert server.events[-1][0] == "close"


@pytest.mark.parametrize("dialect", ["snowflake", "databricks"])
def test_source_default_batch_size_does_not_inherit_sink_write_batches(dialect):
    source, server, uri, _, _ = cloud_fixture(dialect)
    assert source._plan(uri + "&table=items", {}, True).batch_size == 65536
    assert source._plan(uri + "&table=items", {"batch_size": 17}, True).batch_size == 17
    assert not server.events


@pytest.mark.conformance
@pytest.mark.parametrize("dialect", ["snowflake", "databricks"])
def test_cloud_source_conforms_to_source_v1(dialect):
    """SHAPE-CLOUD-001: declared schemas and repeatable Arrow reads satisfy Source v1."""
    from shape.plugins import kit

    source, _, uri, _, _ = cloud_fixture(dialect)
    kit.check_source(source, uri + "&table=items")


@pytest.mark.parametrize("dialect", ["snowflake", "databricks"])
@pytest.mark.parametrize(
    "suffix", ["&password=never-in-uri", "&token=never-in-uri", "&table=", "&table=x&table=y"]
)
def test_source_refuses_before_connection(dialect, suffix):
    source, server, uri, _, _ = cloud_fixture(dialect)
    with pytest.raises(Exception) as exc:
        list(source.read(uri + suffix))
    assert "never-in-uri" not in str(exc.value)
    assert not server.events


@pytest.mark.parametrize("dialect", ["snowflake", "databricks"])
@pytest.mark.parametrize(
    "options,reason",
    [
        ({"batch_size": 0}, "batch_size"),
        ({"batch_size": True}, "batch_size"),
        ({"sample_rows": -1}, "sample_rows"),
        ({"sample_rows": 1.5}, "sample_rows"),
        ({"tables": []}, "tables"),
        ({"tables": "items"}, "tables"),
        ({"unexpected": "do-not-print"}, "unknown source option"),
    ],
)
def test_source_options_fail_before_connection(dialect, options, reason):
    source, server, uri, _, _ = cloud_fixture(dialect)
    with pytest.raises(ShapeError, match=reason):
        list(source.read(uri + "&table=items", **options))
    assert not server.events


@pytest.mark.parametrize("dialect", ["snowflake", "databricks"])
def test_missing_table_and_unknown_uri_option_fail_before_connection(dialect):
    source, server, uri, _, _ = cloud_fixture(dialect)
    with pytest.raises(ShapeError, match="table"):
        source.schema(uri)
    with pytest.raises(ShapeError, match="unknown"):
        list(source.read(uri + "&table=items&unsupported=do-not-print"))
    assert not server.events


@pytest.mark.parametrize("dialect", ["snowflake", "databricks"])
def test_catalog_counts_and_bounded_tablesample(dialect):
    source, server, uri, schema, fields = cloud_fixture(dialect)
    plan = source._plan(uri, {}, False)
    with source._connection(plan) as conn:
        cur = conn.cursor()
        assert source._tables(cur, schema) == [("items", 10000)]
        sample, method = source._sample(cur, plan, schema, "items", fields, 2, 10000, [])
        assert sample.num_rows == 2
        assert method == "tablesample"
        sample, method = source._sample(cur, plan, schema, "items", fields, 0, 10000, [])
        assert sample.num_rows == 0
        assert method == "catalog_only"


def test_snowflake_declared_keys_and_actual_warehouse():
    source, server, uri, schema, _ = cloud_fixture("snowflake")
    plan = source._plan(uri, {}, False)
    with source._connection(plan) as conn:
        cur = conn.cursor()
        assert source._keys(cur, schema, "items") == (["id"], [])
        assert source._provenance(cur, plan) == {"warehouse": "WH"}


def test_databricks_missing_catalog_statistics_is_explicit():
    source, server, uri, schema, _ = cloud_fixture("databricks")
    server.catalog_answers["DESCRIBE TABLE EXTENDED `demo`.`items`"] = (
        ["col_name", "data_type"],
        [],
    )
    with source._connection(source._plan(uri, {}, False)) as conn:
        with pytest.raises(Exception, match="statistics are missing"):
            source._tables(conn.cursor(), schema)


def test_databricks_discovers_unity_catalog_managed_and_external_tables():
    """Unity Catalog table kinds differ from SQL's BASE TABLE spelling."""
    source, _, _, schema, _ = cloud_fixture("databricks")

    class CatalogCursor:
        def execute(self, sql, parameters=None):
            self.sql = sql
            if sql.startswith("SELECT table_name"):
                assert parameters == (schema,)
                assert "'MANAGED'" in sql
                assert "'EXTERNAL'" in sql

        def fetchall(self):
            if self.sql.startswith("SELECT table_name"):
                return [("items",)]
            return [("Statistics", "40000 bytes, 10000 rows")]

    assert source._tables(CatalogCursor(), schema) == [("items", 10000)]


def test_snowflake_profile_persistence_and_sampling(tmp_path):
    """SHAPE-CLOUD-001: catalog/sample fields survive the existing profile format."""
    from shape.profile.reference import load, save

    source, _, uri, _, _ = cloud_fixture("snowflake")
    profile = source.profile_database(uri, sample_rows=2)
    item = profile.tables["items"]
    assert item["row_count"] == 10000
    assert item["sampled_rows"] == 2
    assert item["primary_key"] == ["id"]
    assert profile.provenance == {"warehouse": "WH"}
    path = tmp_path / "cloud.shape"
    save(profile, path)
    restored = load(path)
    assert restored.tables["items"]["sampled_rows"] == 2
    assert restored.tables["items"]["row_count"] == 10000
    assert restored.provenance == {"warehouse": "WH"}


@pytest.mark.parametrize("dialect", ["snowflake", "databricks"])
def test_authentication_failure_never_exposes_option_secret(dialect):
    source, server, uri, _, _ = cloud_fixture(dialect)
    secret = "credential-do-not-echo"
    server.fail_connect = "connection refused " + secret
    option = "password" if dialect == "snowflake" else "token"
    with pytest.raises(Exception) as exc:
        list(source.read(uri + "&table=items", **{option: secret}))
    assert secret not in str(exc.value)
    assert exc.value.__context__ is None


def test_snowflake_informational_foreign_key_evidence():
    source, server, uri, _, _ = cloud_fixture("snowflake")
    server.catalog_answers['SHOW IMPORTED KEYS IN TABLE "PUBLIC"."items"'] = (
        ["fk_name", "pk_table_name", "pk_column_name", "fk_column_name", "key_sequence"],
        [("items_parent", "parent", "id", "id", 1)],
    )
    profile = source.profile_database(uri, sample_rows=2)
    assert profile.to_dict()["relationships"][0]["evidence"] == "declared"
    assert profile.to_dict()["relationships"][0]["parent_columns"] == ["id"]
    assert profile.tables["items"]["columns"]["id"]["fk_evidence"] == "declared"


@pytest.mark.parametrize("dialect", ["snowflake", "databricks"])
def test_nested_values_use_json_projection_only_when_catalog_lacks_children(dialect):
    source, server, uri, schema, _ = cloud_fixture(dialect)
    column_query = next(q for q in server.catalog_answers if q.startswith("SELECT column_name"))
    names, _ = server.catalog_answers[column_query]
    server.catalog_answers[column_query] = (
        names,
        [
            (
                "payload",
                "VARIANT" if dialect == "snowflake" else "STRUCT<key:ARRAY<INT>>",
                "YES",
                None,
                None,
            )
        ],
    )
    nested_type = pa.struct([("key", pa.list_(pa.int32()))])
    fields = (
        pa.schema([pa.field("payload", pa.string(), metadata={b"shape.encoding": b"json"})])
        if dialect == "snowflake"
        else pa.schema([("payload", nested_type)])
    )
    query = source._select(schema, "items", fields)
    assert ("TO_JSON" in query.upper()) == (dialect == "snowflake")
    server.arrow_results[query] = (
        pa.table({"payload": ['{"key":[1,null]}', None]})
        if dialect == "snowflake"
        else pa.table({"payload": pa.array([{"key": [1, None]}, None], nested_type)})
    )
    actual = pa.Table.from_batches(list(source.read(uri + "&table=items")))
    if dialect == "snowflake":
        assert actual.column("payload").to_pylist() == ['{"key":[1,null]}', None]
        assert actual.schema.field("payload").metadata[b"shape.encoding"] == b"json"
    else:
        assert actual.column("payload").type == nested_type
        assert actual.column("payload").to_pylist() == [{"key": [1, None]}, None]
        assert b"shape.encoding" not in actual.schema.field("payload").metadata


def test_databricks_unity_catalog_key_queries_are_schema_scoped():
    source, server, uri, schema, _ = cloud_fixture("databricks")

    class CatalogCursor:
        def __init__(self):
            self.calls = []

        def execute(self, sql, parameters):
            self.calls.append((sql, parameters))

        def fetchall(self):
            if len(self.calls) == 1:
                return [("id",)]
            return [("items_parent", "parent", "id", "id")]

    cur = CatalogCursor()
    assert source._keys(cur, schema, "items") == (["id"], [("items_parent", "parent", "id", "id")])
    assert all(parameters == ("demo", "items") for _, parameters in cur.calls)
    assert "information_schema.table_constraints" in cur.calls[0][0]
    assert "position_in_unique_constraint=pk.ordinal_position" in cur.calls[1][0]


@pytest.mark.parametrize("dialect", ["snowflake", "databricks"])
def test_cloud_cli_and_bridge_profile_catalog_counts(dialect, monkeypatch, tmp_path):
    import shape
    from shape.bridge.core import Bridge
    from shape.cli.main import main

    source, server, uri, _, _ = cloud_fixture(dialect)
    monkeypatch.setattr(
        source.sink_class, "default_connect", lambda self, **kw: server.connect(**kw)
    )
    output = tmp_path / "cloud.shape"
    assert main(["profile", uri, "--sample-rows", "2", "-o", str(output)]) == 0
    assert shape.load(output).tables["items"]["sampled_rows"] == 2
    bridge = Bridge(tmp_path / "jobs")
    try:
        result = bridge.handle(
            {
                "api_version": "1.2",
                "command": "profile",
                "args": {"source": uri, "output": str(output), "sample_rows": 2},
            }
        )
        assert result["ok"], result
        assert result["result"]["tables"]["items"]["rows"] == 10000
        artifact = shape.load(output)
        assert artifact.tables["items"]["sampled_rows"] == 2
        assert uri not in json.dumps(artifact.to_dict())
    finally:
        bridge.close()


@pytest.mark.parametrize("dialect", ["snowflake", "databricks"])
@pytest.mark.parametrize("uppercase", [False, True])
@pytest.mark.parametrize("explicit_output", [False, True])
def test_cloud_bridge_artifact_uses_safe_capture(
    dialect, uppercase, explicit_output, monkeypatch, tmp_path
):
    import shape
    from shape.bridge.core import Bridge

    source, server, uri, schema, _ = cloud_fixture(dialect)
    columns = next(q for q in server.catalog_answers if q.startswith("SELECT column_name"))
    names, rows = server.catalog_answers[columns]
    server.catalog_answers[columns] = (
        names,
        [*rows, ("email", "VARCHAR", "YES", None, None)],
    )
    fields = source.schema(uri + "&table=items")
    query = source._select(schema, "items", fields)
    sensitive = "person@example.com"
    server.arrow_results[
        query
        + (
            " TABLESAMPLE (0.04) LIMIT 2"
            if dialect == "snowflake"
            else " TABLESAMPLE (0.04 PERCENT) LIMIT 2"
        )
    ] = pa.table({"id": pa.array([1, 2], type=pa.int32()), "email": [sensitive] * 2})
    monkeypatch.setattr(
        source.sink_class, "default_connect", lambda self, **kw: server.connect(**kw)
    )
    if uppercase:
        uri = uri.replace(dialect, dialect.upper(), 1)
    output = tmp_path / "safe-cloud.shape"
    bridge = Bridge(tmp_path / "jobs")
    try:
        args = {"source": uri, "sample_rows": 2}
        if explicit_output:
            args["output"] = str(output)
        result = bridge.handle(
            {
                "api_version": "1.2",
                "command": "profile",
                "args": args,
            }
        )
        assert result["ok"], result
        artifact = shape.load(result["result"]["path"])
        assert artifact.tables["items"]["sampled_rows"] == 2
        assert artifact.tables["items"]["row_count"] == 10000
        assert sensitive not in json.dumps(artifact.to_dict())
        assert sensitive not in json.dumps(result)
    finally:
        bridge.close()


@pytest.mark.parametrize("dialect", ["snowflake", "databricks"])
@pytest.mark.parametrize("depth", [None, 0, 1])
def test_public_cloud_profile_preserves_nested_depth(dialect, depth, monkeypatch):
    import shape
    from shape.plugins.host import default_host

    source, _, uri, _, _ = cloud_fixture(dialect)
    sample = pa.table({"id": [1, 2], "items": [[{"x": 1}], []]})
    monkeypatch.setattr(source, "_sample", lambda *args: (sample, "fixture"))
    host = default_host()
    monkeypatch.setattr(
        host, "records", lambda group: [type("Record", (), {"group": group, "name": "db"})()]
    )
    monkeypatch.setattr(host, "try_get", lambda group, name: source)
    options = {} if depth is None else {"max_depth": depth}
    profile = shape.profile(uri, sample_rows=2, tables=["items"], **options)
    table = profile.tables["items"]
    column = table["columns"]["items"]
    if depth == 0:
        assert "children" not in column
    else:
        child = column["children"][0]
        assert child["path"] == "$.items[]"
        assert ("children" in child) is (depth is None)
    assert table["row_count"] == 10000 and table["sampled_rows"] == 2
    assert table["sampling"]["requested"] == 2
    assert table["sample_method"] == "fixture"
    assert table["columns"]["id"]["is_primary_key"]
    assert table["columns"]["id"]["declared_type"] == (
        "NUMBER" if dialect == "snowflake" else "INT"
    )
    assert profile.provenance == ({"warehouse": "WH"} if dialect == "snowflake" else None)


@pytest.mark.parametrize("dialect", ["snowflake", "databricks"])
@pytest.mark.parametrize("depth", [-1, 65, True])
def test_cloud_nested_depth_rejected_before_connection(dialect, depth):
    source, server, uri, _, _ = cloud_fixture(dialect)
    with pytest.raises(ValueError, match="max_depth"):
        source.profile_database(uri, max_depth=depth)
    assert not server.events


@pytest.mark.parametrize("dialect", ["snowflake", "databricks"])
def test_cloud_nested_depth_keeps_unknown_options_closed(dialect):
    source, server, uri, _, _ = cloud_fixture(dialect)
    with pytest.raises(ShapeError, match="unknown source option"):
        source.profile_database(uri, max_depth=1, unknown_option=True)
    assert not server.events


@pytest.mark.parametrize("dialect", ["snowflake", "databricks"])
def test_public_catalog_and_sample_recordings(dialect, tmp_path):
    import shape
    from shape.artifact.io import ArtifactNotVerifiedWarning
    from shape.plugins.host import default_host

    _, server, uri, schema, _ = cloud_fixture(dialect)
    source = default_host().get("shape.sources", dialect)
    catalog = source.profile_database(uri, tables=["items"], sample_rows=0, connect=server.connect)
    item = catalog.tables["items"]
    assert (item["row_count"], item["sampled_rows"], item["primary_key"]) == (10000, 0, ["id"])
    assert item["columns"]["id"]["is_primary_key"]
    assert item["columns"]["id"]["null_rate"] is None
    assert not any(event[0].startswith("fetch") for event in server.events)
    assert any(
        event[0] == "execute" and tuple(event[2] or ()) == (schema, "items")
        for event in server.events
    )
    server.events.clear()
    sampled = source.profile_database(
        uri, tables=["items"], sample_rows=2, batch_size=1, connect=server.connect
    )
    item = sampled.tables["items"]
    assert (item["row_count"], item["sampled_rows"]) == (10000, 2)
    assert sum(statement.endswith("LIMIT 2") for statement in server.statements()) == 1
    if dialect == "databricks":
        assert [event[2] for event in server.events if event[0] == "fetchmany_arrow"] == [1, 1]
    path = tmp_path / "sample.shape"
    shape.save(sampled, path)
    with pytest.warns(ArtifactNotVerifiedWarning):
        reopened = shape.load(path)
    assert reopened.tables["items"]["sampled_rows"] == 2


def test_snowflake_reader_requests_exact_decimal_transport(monkeypatch):
    source, server, uri, _, _ = cloud_fixture("snowflake")
    monkeypatch.setenv("SNOWFLAKE_PASSWORD", "fixture-password")
    source.schema(uri + "&table=items")
    settings = server.events[0][1]
    assert settings["arrow_number_to_decimal"] is True
    assert settings["password"] == "fixture-password"
    assert settings["session_parameters"]["TIMEZONE"] == "UTC"


@pytest.mark.parametrize(
    ("dialect", "options"),
    [
        ("snowflake", {"client_id": "fixture-client"}),
        ("snowflake", {"token": "fixture-secret"}),
        ("databricks", {"password": "fixture-secret"}),
        ("databricks", {"client_id": "fixture-client"}),
        ("databricks", {"private_key_passphrase": "fixture-secret"}),
    ],
)
def test_cloud_source_rejects_auth_inputs_for_other_route(dialect, options):
    source, server, uri, _, _ = cloud_fixture(dialect)
    with pytest.raises(ShapeError, match="source option|client_secret"):
        source.schema(uri + "&table=items", **options)
    assert not server.events


def test_snowflake_key_pair_uses_driver_der_and_reference(monkeypatch, tmp_path):
    import sys
    from types import SimpleNamespace

    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    from shape_databases.cloud_readers import SnowflakeSource

    _, server, uri, _, _ = cloud_fixture("snowflake")
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    path = tmp_path / "fixture.pem"
    path.write_bytes(
        key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.BestAvailableEncryption(b"fixture-passphrase"),
        )
    )
    path.chmod(0o600)
    monkeypatch.setenv("SHAPE_FIXTURE_PEM_PASSPHRASE", "fixture-passphrase")
    monkeypatch.setitem(sys.modules, "snowflake.connector", SimpleNamespace(connect=server.connect))
    SnowflakeSource().schema(
        uri + "&table=items",
        private_key=f"file://{path}",
        private_key_passphrase="env://SHAPE_FIXTURE_PEM_PASSPHRASE",
    )
    kwargs = server.events[0][1]
    assert kwargs["private_key"] == key.private_bytes(
        serialization.Encoding.DER,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    )
    assert "password" not in kwargs and kwargs["arrow_number_to_decimal"] is True


@pytest.mark.parametrize("mode", ["token", "oauth"])
def test_databricks_driver_auth_requests(mode, monkeypatch):
    import base64
    import io
    import sys
    import urllib.request
    from types import SimpleNamespace
    from urllib.parse import parse_qs

    from shape_databases.cloud_readers import DatabricksSource

    _, server, uri, _, _ = cloud_fixture("databricks")
    requests = []

    def token_endpoint(request, *, timeout):
        requests.append((request, timeout))
        return io.BytesIO(b'{"access_token":"fixture-access"}')

    monkeypatch.setattr(urllib.request, "urlopen", token_endpoint)
    monkeypatch.setitem(sys.modules, "databricks.sql", SimpleNamespace(connect=server.connect))
    monkeypatch.setenv("SHAPE_FIXTURE_CLIENT_SECRET", "fixture-secret")
    monkeypatch.setenv("SHAPE_FIXTURE_TOKEN", "fixture-access")
    options = (
        {"token": "env://SHAPE_FIXTURE_TOKEN"}
        if mode == "token"
        else {"client_id": "fixture-client", "client_secret": "env://SHAPE_FIXTURE_CLIENT_SECRET"}
    )
    DatabricksSource().schema(uri + "&table=items", **options)
    kwargs = server.events[0][1]
    assert kwargs["access_token"] == "fixture-access"
    assert kwargs["http_path"] == "/sql/1.0/warehouses/id"
    assert kwargs["catalog"] == "main" and kwargs["schema"] == "demo"
    assert kwargs["session_configuration"]["spark.sql.session.timeZone"] == "UTC"
    assert "client_secret" not in kwargs and "client_id" not in kwargs
    if mode == "oauth":
        [(request, timeout)] = requests
        assert request.full_url == "https://host/oidc/v1/token"
        assert request.get_method() == "POST" and timeout == 30
        assert parse_qs(request.data.decode()) == {
            "grant_type": ["client_credentials"],
            "scope": ["all-apis"],
        }
        _, basic = request.get_header("Authorization").split()
        assert base64.b64decode(basic) == b"fixture-client:fixture-secret"
    else:
        assert not requests


def test_databricks_minted_token_is_redacted_from_driver_connection_error(monkeypatch):
    import sys
    from types import SimpleNamespace

    from shape_databases import databricks
    from shape_databases.cloud_readers import DatabricksSource

    _, server, uri, _, _ = cloud_fixture("databricks")
    server.fail_connect = "connector refused fixture-minted-token"
    monkeypatch.setattr(databricks, "oauth_token", lambda *_: "fixture-minted-token")
    monkeypatch.setitem(sys.modules, "databricks.sql", SimpleNamespace(connect=server.connect))
    monkeypatch.setenv("SHAPE_FIXTURE_CLIENT_SECRET", "fixture-secret")
    credential_ref = "env://SHAPE_FIXTURE_CLIENT_SECRET"
    with pytest.raises(ShapeError, match="connector refused") as exc:
        DatabricksSource().schema(
            uri + "&table=items",
            client_id="fixture-client",
            client_secret=credential_ref,
        )
    assert "fixture-minted-token" not in str(exc.value)
    assert exc.value.__context__ is None


@pytest.mark.parametrize("dialect", ["snowflake", "databricks"])
def test_recorded_cloud_arrow_rows_preserve_quoted_names_and_declared_types(dialect):
    import datetime as dt
    from urllib.parse import quote_plus

    source, server, uri, schema, _ = cloud_fixture(dialect)
    snow = dialect == "snowflake"
    catalog_query = next(sql for sql in server.catalog_answers if sql.startswith("SELECT column"))
    table = 'Mixed"Case' if snow else "select"
    payload = '{"values":[1,null]}' if snow else {"values": [1, None]}
    nested = pa.string() if snow else pa.struct([("values", pa.list_(pa.int32()))])
    fields, _ = server.catalog_answers[catalog_query]
    server.catalog_answers[catalog_query] = (
        fields,
        [
            ("MixedCase", "NUMBER" if snow else "INT", "NO", 9, 0),
            ("ExactValue", "NUMBER" if snow else "DECIMAL(38,9)", "YES", 38, 9),
            ("LocalAt", "TIMESTAMP_NTZ", "NO", None, None),
            ("ZonedAt", "TIMESTAMP_TZ" if snow else "TIMESTAMP", "NO", None, None),
            ("Payload", "VARIANT" if snow else "STRUCT<values:ARRAY<INT>>", "YES", None, None),
        ],
    )
    query = (
        'SELECT "MixedCase", "ExactValue", "LocalAt", "ZonedAt", TO_JSON("Payload")'
        ' AS "Payload" FROM "PUBLIC"."Mixed""Case"'
        if snow
        else "SELECT `MixedCase`, `ExactValue`, `LocalAt`, `ZonedAt`, `Payload` "
        "FROM `demo`.`select`"
    )
    amount = Decimal("12345678901234567890123456789.123456789")
    local = dt.datetime(2024, 1, 2, 3, 4, 5, 123456)
    zone = dt.timezone(dt.timedelta(hours=9))
    instant = local.replace(tzinfo=zone)
    server.arrow_results[query] = pa.table(
        {
            "MixedCase": pa.array([1, 2], pa.int64()),
            "ExactValue": pa.array([amount, None], pa.decimal128(38, 9)),
            "LocalAt": pa.array([local] * 2, pa.timestamp("us")),
            "ZonedAt": pa.array([instant] * 2, pa.timestamp("us", "+09:00")),
            "Payload": pa.array([payload, None], nested),
        }
    )
    table_uri = uri + "&table=" + quote_plus(table)
    declared = source.schema(table_uri)
    rows = pa.Table.from_batches(source.read(table_uri, batch_size=1), schema=declared)
    assert rows["MixedCase"].type == pa.int32() and not declared.field("MixedCase").nullable
    assert rows["ExactValue"].to_pylist() == [amount, None]
    assert rows["LocalAt"][0].as_py() == local
    assert rows["ZonedAt"].type == pa.timestamp("us", "UTC")
    assert rows["ZonedAt"][0].as_py() == instant.astimezone(dt.UTC)
    assert rows["Payload"].to_pylist() == [payload, None]
    assert ("execute", query, None) in server.events
    assert any(
        event[0] == "execute" and tuple(event[2] or ()) == (schema, table)
        for event in server.events
    )


@pytest.mark.parametrize("dialect", ["snowflake", "databricks"])
def test_cloud_rows_fail_when_catalog_is_visible_but_select_is_denied(dialect):
    from shape_databases.testing import FakeDriverError

    source, server, uri, _, _ = cloud_fixture(dialect)
    table_uri = uri + "&table=items"

    def connect(**kwargs):
        connection = server.connect(**kwargs)
        cursor_factory = connection.cursor

        def cursor():
            result = cursor_factory()
            execute = result.execute

            def require_select_permission(sql, params=None):
                if sql in server.arrow_results:
                    raise FakeDriverError("select privilege denied for this identity")
                return execute(sql, params)

            result.execute = require_select_permission
            return result

        connection.cursor = cursor
        return connection

    assert source.schema(table_uri, connect=connect).names == ["id"]
    with pytest.raises(ShapeError, match="select privilege denied"):
        list(source.read(table_uri, connect=connect))
    assert server.events[-1] == ("close",)
