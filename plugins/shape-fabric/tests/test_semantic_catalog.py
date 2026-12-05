"""R1 WP5 local and workspace semantic model contracts."""

import base64
import json
import shutil
from contextlib import contextmanager
from pathlib import Path

import pyarrow as pa
import pytest
from fake_sempy import FakeFabric, install, retail
from shape_fabric.semantic_source import SemanticModelSource

import shape
from shape.errors import ShapeError
from shape.plugins.host import default_host

pytestmark = pytest.mark.conformance

FIXTURE = Path(__file__).resolve().parents[3] / "tests/importers/fixtures/sales_model/definition"
WS = "36dbe1b1-1ac8-4edd-9157-68fb4c3aa29d"
MODEL = "a9bc6f1c-285b-477a-9c82-c77ecc603aaa"
OP = "740beda0-3814-4d39-b0b9-edbbb2195510"
API = "https://api.fabric.microsoft.com/v1"
DEFINITION = f"{API}/workspaces/{WS}/semanticModels/{MODEL}/getDefinition?format=TMDL"
SPN = {
    "auth": "spn",
    "tenant_id": "test-tenant",
    "client_id": "test-client",
    "client_secret": "offline-spn-secret",
}


def folder_source():
    return default_host().get("shape.sources", "tmdl")


def test_folder_catalog_preserves_semantic_objects_without_rows(tmp_path, monkeypatch):
    project = tmp_path / "Sales project"
    definition = project / "Sales.SemanticModel" / "definition"
    shutil.copytree(FIXTURE, definition)
    (project / "Sales.pbip").write_text("{}", encoding="utf-8")
    import shape_fabric.semantic_source as module

    def no_sempy():
        pytest.fail("opening a folder must not use sempy")

    monkeypatch.setattr(module, "fabric", no_sempy)
    source = folder_source()
    catalog = source.read_catalog(project)
    assert catalog["name"] == "Sales"
    assert "Customer Master" in catalog["tables"]
    sales = catalog["tables"]["Sales"]
    assert sales["columns"]["SaleId"]["data_type"] == "int64"
    assert sales["columns"]["Net Amount"]["expression"] == "[Amount] - [Cost]"
    assert sales["measures"]["Total Amount"]["expression"] == "SUM(Sales[Amount])"
    assert "Sql.Database" in sales["partitions"]["Sales"]["expression"]
    assert catalog["relationships"]["r_reversed"]["from_cardinality"] == "one"
    assert catalog["relationships"]["r_reversed"]["to_cardinality"] == "many"
    assert catalog["relationships"]["r_reversed"]["cross_filter_direction"] == "bothDirections"
    assert catalog["roles"]["Reader"]["model_permission"] == "read"
    assert any(item["element"].endswith("Weird") for item in catalog["omissions"])
    schema = source.schema(project, table="Sales")
    assert schema.field("SaleId").type == pa.int64()
    assert "Net Amount" in schema.names
    with pytest.raises(ShapeError, match="backing source|deployed model"):
        list(source.read(project))


def test_folder_rejects_ambiguous_or_malformed_models(tmp_path):
    source = folder_source()
    for name in ("A", "B"):
        path = tmp_path / f"{name}.SemanticModel" / "definition"
        shutil.copytree(FIXTURE, path)
    with pytest.raises(ShapeError, match="multiple semantic model"):
        source.read_catalog(tmp_path)
    bad = tmp_path / "A.SemanticModel" / "definition" / "tables" / "Sales.tmdl"
    bad.write_text("table 'Unclosed\n", encoding="utf-8")
    with pytest.raises(ShapeError, match="unterminated quote"):
        source.read_catalog(bad.parents[1])


def test_folder_preserves_quoted_names_hierarchy_and_role_filter(tmp_path):
    (tmp_path / "model.tmdl").write_text("model Model\n", encoding="utf-8")
    (tmp_path / "table.tmdl").write_text(
        "table 'O''Brien'\n"
        "\tcolumn 'City.Name'\n\t\tdataType: string\n"
        "\thierarchy Places\n\t\tlevel 'First level'\n\t\t\tcolumn: 'City.Name'\n",
        encoding="utf-8",
    )
    (tmp_path / "roles.tmdl").write_text(
        "role Reader\n\tmodelPermission: read\n\ttablePermission 'O''Brien' = TRUE()\n"
        "\tmember LocalFixtureUser\n",
        encoding="utf-8",
    )
    catalog = folder_source().read_catalog(tmp_path)
    assert catalog["tables"]["O'Brien"]["hierarchies"]["Places"]["levels"] == [
        {"name": "First level", "column": "City.Name"}
    ]
    assert catalog["roles"]["Reader"]["table_permissions"] == {"O'Brien": "TRUE()"}
    assert any(item["element"] == "role Reader" for item in catalog["omissions"])


def parts():
    return [
        {
            "path": "definition/" + path.relative_to(FIXTURE).as_posix(),
            "payloadType": "InlineBase64",
            "payload": base64.b64encode(path.read_bytes()).decode("ascii"),
        }
        for path in sorted(FIXTURE.rglob("*.tmdl"))
    ]


def source_from(replies):
    from shape_fabric.fabric_api import tuple_transport

    def respond(method, url, headers, body, timeout):
        expected, status, response_headers, payload = replies.pop(0)
        assert (method, url) == expected
        assert headers["Authorization"] == "Bearer local-test"
        return status, response_headers, json.dumps(payload).encode()

    return SemanticModelSource(transport=tuple_transport(respond), sleep=lambda _: None)


def credential(scope):
    assert scope == "https://api.fabric.microsoft.com/.default"
    return "local-test"


def test_workspace_listing_and_async_definition_decode():
    workspaces = {"value": [{"displayName": "EU Sales", "id": WS}]}
    listing = {"value": [{"displayName": "Model / Sales", "id": MODEL, "type": "SemanticModel"}]}
    replies = [
        (("GET", f"{API}/workspaces"), 200, {}, workspaces),
        (("GET", f"{API}/workspaces/{WS}/items?type=SemanticModel"), 200, {}, listing),
        (("GET", f"{API}/workspaces/{WS}/items?type=SemanticModel"), 200, {}, listing),
        (("POST", DEFINITION), 202, {"location": f"{API}/operations/{OP}", "retry-after": "0"}, {}),
        (("GET", f"{API}/operations/{OP}"), 200, {}, {"status": "Succeeded"}),
        (("GET", f"{API}/operations/{OP}/result"), 200, {}, {"definition": {"parts": parts()}}),
    ]
    source = source_from(replies)
    out = source.read_catalog("semantic-model://EU%20Sales", credential=credential)
    assert out == {"workspace_id": WS, "models": [{"id": MODEL, "name": "Model / Sales"}]}
    out = source.read_catalog(f"semantic-model://{WS}/Model%20%2F%20Sales", credential=credential)
    assert (out["workspace_id"], out["model_id"]) == (WS, MODEL)
    assert "Net Amount" in out["tables"]["Sales"]["columns"]
    assert replies == []


def test_workspace_listing_checks_all_pages_before_resolving_a_name():
    url = f"{API}/workspaces/{WS}/items?type=SemanticModel"
    models = {"value": [{"displayName": "Sales", "id": MODEL, "type": "SemanticModel"}]}
    later = {"value": [{"displayName": "Sales", "id": OP, "type": "SemanticModel"}]}
    replies = [
        (("GET", url), 200, {}, {**models, "continuationToken": "next"}),
        (("GET", url + "&continuationToken=next"), 200, {}, later),
    ]
    with pytest.raises(ShapeError, match="unambiguous semantic model"):
        source_from(replies).read_catalog(f"semantic-model://{WS}/Sales", credential=credential)
    assert replies == []


@pytest.mark.parametrize(
    "status,headers,payload,match",
    [
        (403, {}, {"error": "private-diagnostic"}, "read and write permissions"),
        (
            200,
            {},
            {
                "definition": {
                    "parts": [{"path": "../bad.tmdl", "payload": "", "payloadType": "InlineBase64"}]
                }
            },
            "part path",
        ),
        (
            200,
            {},
            {
                "definition": {
                    "parts": [
                        {
                            "path": "definition/model.tmdl",
                            "payload": "!invalid",
                            "payloadType": "InlineBase64",
                        }
                    ]
                }
            },
            "base64",
        ),
        (202, {"location": "https://other.invalid/v1/operations/" + OP}, {}, "operation URL"),
    ],
)
def test_definition_failures_are_explicit_and_do_not_echo_service_body(
    status, headers, payload, match
):
    source = source_from([(("POST", DEFINITION), status, headers, payload)])
    with pytest.raises(ShapeError, match=match) as error:
        source.read_catalog(f"semantic-model://{WS}/{MODEL}", credential=credential)
    assert "private-diagnostic" not in str(error.value)


def test_external_profile_and_rows_use_explicit_semantic_link_identity(monkeypatch):
    fab = FakeFabric(retail())
    install(monkeypatch, fab)
    active = []

    @contextmanager
    def spn(tenant, client, *, client_secret):
        assert (tenant, client, client_secret) == (
            "test-tenant",
            "test-client",
            "offline-spn-secret",
        )
        active.append(True)
        try:
            yield
        finally:
            active.pop()

    monkeypatch.setattr(fab, "set_service_principal", spn, raising=False)
    evaluate = fab.evaluate_dax

    def evaluate_as_spn(**kwargs):
        assert active == [True]
        return evaluate(**kwargs)

    monkeypatch.setattr(fab, "evaluate_dax", evaluate_as_spn)
    source = SemanticModelSource()
    uri = "semantic-model://Sales/Retail/Customer"
    # Identity remains in effect through materialization and is then restored.
    rows = list(source.read(uri, max_rows=2, batch_rows=1, **SPN))
    assert [batch.num_rows for batch in rows] == [1, 1]
    assert "TOPN(2" in fab.called("evaluate_dax")[-1]["dax"]
    assert sum(batch.num_rows for batch in source.read(uri, **SPN)) == 4
    assert "TOPN(1000" in fab.called("evaluate_dax")[-1]["dax"]
    profile = source.profile_model(uri, max_rows=1, **SPN)
    assert profile.tables["Customer"]["row_count"] == 1
    assert fab.called("read_table") == [] and active == []
    with pytest.raises(ShapeError, match="as_role.*service principal"):
        list(source.read(uri, as_role="Reader", **SPN))

    def too_many(**kwargs):
        kwargs["dax_string"] = kwargs["dax_string"].replace("TOPN(2,", "TOPN(4,")
        return evaluate(**kwargs)

    monkeypatch.setattr(fab, "evaluate_dax", too_many)
    with pytest.raises(ShapeError, match="more rows than max_rows"):
        list(source.read(uri, max_rows=2, **SPN))

    def deny(**kwargs):
        raise RuntimeError("403 rejected offline-spn-secret")

    monkeypatch.setattr(fab, "evaluate_dax", deny)
    with pytest.raises(ShapeError, match="cannot read table") as failure:
        list(source.read(uri, max_rows=2, **SPN))
    assert "offline-spn-secret" not in str(failure.value)


def test_capabilities_distinguish_offline_and_workspace_catalogs():
    (offline,) = shape.engine_capabilities(
        platform="semantic-model", adapter="tmdl", operation="read_catalog"
    )
    (remote,) = shape.engine_capabilities(
        platform="semantic-model", adapter="semantic-model", operation="read_catalog"
    )
    assert {op.name for op in offline.operations} == {"read_catalog", "read_schema"}
    assert not any(op.auth_inputs or op.dependencies for op in offline.operations)
    (catalog,) = [op for op in remote.operations if op.name == "read_catalog"]
    (read,) = [op for op in remote.operations if op.name == "read_table"]
    assert catalog.entry_point == "Source.read_catalog" and not catalog.dependencies
    assert "semantic-link-sempy" in read.dependencies


def test_catalog_keeps_whitespace_inside_multiline_expressions(tmp_path):
    (tmp_path / "Sales.tmdl").write_text(
        "table Sales\n"
        "\tcolumn 'Calculated Amount' =\n"
        '\t\t\tVAR Label = "first\n'
        "\n"
        '\t\t\t  second  "\n'
        "\t\t\tRETURN Label\n"
        "\t\tdataType: string\n"
        "\tpartition Sales = m\n"
        "\t\tsource =\n"
        "\t\t\t\tlet\n"
        '\t\t\t\t    Label = "first\n'
        "\t\t\t\t\n"
        '\t\t\t\t      second  "\n'
        "\t\t\t\tin Label\n",
        encoding="utf-8",
    )
    table = folder_source().read_catalog(tmp_path)["tables"]["Sales"]
    assert table["columns"]["Calculated Amount"]["expression"] == (
        'VAR Label = "first\n\n  second  "\nRETURN Label'
    )
    assert table["partitions"]["Sales"]["expression"] == (
        'let\n    Label = "first\n\n      second  "\nin Label'
    )


def test_shape_profile_enriches_metadata_under_the_explicit_identity(monkeypatch):
    from shape.profile.reference.sources import source_options

    fab = FakeFabric(retail())
    install(monkeypatch, fab)
    active = []

    @contextmanager
    def spn(*args, **kwargs):
        active.append(True)
        try:
            yield
        finally:
            active.pop()

    monkeypatch.setattr(fab, "set_service_principal", spn, raising=False)
    original = fab.list_columns

    def require_identity(**kwargs):
        if not active:
            raise RuntimeError("wrong identity for model metadata")
        return original(**kwargs)

    monkeypatch.setattr(fab, "list_columns", require_identity)
    with source_options(max_rows=1, **SPN):
        profile = shape.profile("semantic-model://Sales/Retail/Customer")
    assert profile.to_dict()["row_count"] == 1
    assert not active


def test_catalog_decodes_fenced_expression_body(tmp_path):
    fence = "`" * 3
    (tmp_path / "Model.tmdl").write_text(
        "table Sales\n"
        "\tcolumn Amount\n"
        "\t\tdataType: decimal\n"
        f"\tmeasure 'Total Sales' = {fence}\n"
        "\t\t\t  VAR Total = SUM(Sales[Amount])  \n"
        "\n"
        "\t\t\t  RETURN Total\n"
        "\t\t\t\n"
        f"\t\t\t{fence}\n",
        encoding="utf-8",
    )
    catalog = folder_source().read_catalog(tmp_path)
    measure = catalog["tables"]["Sales"]["measures"]["Total Sales"]
    assert measure["expression"] == "  VAR Total = SUM(Sales[Amount])  \n\n  RETURN Total\n"


def test_partial_table_declarations_combine_and_reject_conflicts(tmp_path):
    (tmp_path / "Sales.tmdl").write_text(
        "table Sales\n\tisHidden\n\tcolumn Amount\n\t\tdataType: decimal\n", encoding="utf-8"
    )
    measures = tmp_path / "measures.tmdl"
    measure = "\tmeasure 'Total Sales' = SUM(Sales[Amount])\n"
    measures.write_text("table Sales\n" + measure, encoding="utf-8")
    table = folder_source().read_catalog(tmp_path)["tables"]["Sales"]
    assert table["hidden"] is True
    assert "Amount" in table["columns"] and "Total Sales" in table["measures"]

    conflict = tmp_path / "conflict.tmdl"
    conflict.write_text("table Sales\n" + measure, encoding="utf-8")
    with pytest.raises(ShapeError, match="duplicate.*measure"):
        folder_source().read_catalog(tmp_path)
    conflict.write_text("table Sales\n\tisHidden: false\n", encoding="utf-8")
    with pytest.raises(ShapeError, match="duplicate.*isHidden"):
        folder_source().read_catalog(tmp_path)


def test_catalog_decodes_quoted_measure_and_column_properties(tmp_path):
    (tmp_path / "Sales.tmdl").write_text(
        "table Sales\n"
        "\tcolumn Amount\n"
        "\t\tdataType: decimal\n"
        '\t\tformatString: "0.00"\n'
        "\tmeasure 'Total Sales' = SUM(Sales[Amount])\n"
        '\t\tdisplayFolder: " My ""Amazing"" Measures"\n'
        '\t\tformatString: " 0.00 " \n',
        encoding="utf-8",
    )
    table = folder_source().read_catalog(tmp_path)["tables"]["Sales"]
    assert table["columns"]["Amount"]["format_string"] == "0.00"
    assert table["measures"]["Total Sales"]["display_folder"] == ' My "Amazing" Measures'
    assert table["measures"]["Total Sales"]["format_string"] == " 0.00 "
