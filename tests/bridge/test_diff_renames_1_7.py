import json
import shutil
from pathlib import Path

import pyarrow as pa  # type: ignore[import-untyped]
import pytest
import vectors_lib
from jsonschema_lite import validate

import shape
from shape.bridge.core import Bridge
from shape.bridge.schemas import all_schemas

RENAMES = {"orders": {"old": "new"}}
VECTORS = Path(__file__).resolve().parents[2] / "docs" / "bridge" / "vectors"


@pytest.fixture
def request_args(tmp_path: Path) -> dict[str, str]:
    result = {}
    for side, column in (("before", "old"), ("after", "new")):
        path = tmp_path / f"{side}.shape"
        profile = shape.profile(pa.table({column: ["new", "paid"] * 50}), name="orders")
        shape.save(profile, path, capture="full")
        result[side] = str(path)
    return result


@pytest.mark.parametrize("minor", range(7))
def test_old_clients_get_the_original_unknown_argument(
    minor: int, request_args: dict[str, str], tmp_path: Path
) -> None:
    result = Bridge(tmp_path / "jobs").handle(
        {
            "api_version": f"1.{minor}",
            "command": "diff",
            "args": {**request_args, "renames": RENAMES},
        }
    )
    project_args = "project, source, " if minor else ""
    assert result["error"] == {
        "group": "usage",
        "code": "usage.unknown_argument",
        "message": "diff does not take argument(s): renames",
        "hint": "it takes: after, before, column_thresholds, ignore_columns, only_columns, "
        f"policy, {project_args}thresholds",
    }


@pytest.mark.parametrize("with_project", [False, True])
def test_17_diff_pairs_the_columns(
    request_args: dict[str, str], tmp_path: Path, with_project: bool
) -> None:
    if with_project:
        project = tmp_path / "shape.yml"
        project.write_text(
            "format: shape-project\nversion: 1\nsources:\n  orders:\n    path: orders.csv\n",
            encoding="utf-8",
        )
        request_args["project"] = str(project)
    response = Bridge(tmp_path / "jobs").handle(
        {
            "api_version": "1.7",
            "command": "diff",
            "args": {**request_args, "renames": RENAMES},
        }
    )
    assert response["ok"], response
    (change,) = response["result"]["changes"]
    assert (change["kind"], change["renamed_from"], change["column"]) == (
        "column_renamed",
        "old",
        "new",
    )


def test_17_diff_names_an_unknown_column(request_args: dict[str, str], tmp_path: Path) -> None:
    response = Bridge(tmp_path / "jobs").handle(
        {
            "api_version": "1.7",
            "command": "diff",
            "args": {**request_args, "renames": {"orders": {"old": "missing"}}},
        }
    )
    assert response["error"]["code"] == "input.invalid_value"
    assert "orders.old=missing" in response["error"]["message"]


def test_17_diff_redacts_values_from_a_classified_baseline(tmp_path: Path) -> None:
    paths = {}
    for side, column, values in (
        ("before", "old", ["former@example.org"] * 100),
        ("after", "new", ["unknown"] * 100),
    ):
        path = tmp_path / f"{side}.shape"
        profile = shape.profile(pa.table({column: values}), name="orders")
        shape.save(profile, path, capture="full")
        paths[side] = str(path)
    response = Bridge(tmp_path / "jobs").handle(
        {"api_version": "1.7", "command": "diff", "args": {**paths, "renames": RENAMES}}
    )
    assert response["ok"], response
    changes = response["result"]["changes"]
    assert "new_categorical_values" in {c["kind"] for c in changes}
    assert all(c["redacted"] and c["baseline"] is None and c["current"] is None for c in changes)


def test_17_diff_vectors(tmp_path: Path) -> None:
    for source in (VECTORS / "fixtures" / "diff_renames").glob("*.csv"):
        shutil.copy(source, tmp_path)
    bridge = Bridge(tmp_path / "jobs")
    doc = json.loads((VECTORS / "1.7" / "diff.json").read_text(encoding="utf-8"))
    schemas = all_schemas()
    assert doc["format"] == "shape-bridge-vectors" and doc["version"] == 1
    for case in doc["cases"]:
        request = vectors_lib.substitute(case["request"], str(tmp_path))
        expected = vectors_lib.substitute(case["response"], str(tmp_path))
        command = request["command"]
        assert validate(request, schemas[f"commands/{command}.request.schema.json"]) == []
        actual = bridge.handle(request)
        expected["api_version"] = actual["api_version"]
        assert vectors_lib.matches(expected, actual) == [], case["name"]
        assert validate(actual, schemas["response.schema.json"]) == []
        if actual["ok"]:
            assert (
                validate(actual["result"], schemas[f"commands/{command}.result.schema.json"]) == []
            )
