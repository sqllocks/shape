"""Replay the 1.7 profile vectors and verify the saved capture modes."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest
import vectors_lib
from jsonschema_lite import validate

import shape
from shape.bridge.core import Bridge
from shape.bridge.schemas import all_schemas

VECTORS = Path(__file__).resolve().parents[2] / "docs" / "bridge" / "vectors"


def test_profile_capture_vectors(tmp_path: Path) -> None:
    shutil.copy(VECTORS / "fixtures" / "a.csv", tmp_path)
    bridge = Bridge(tmp_path / "jobs")
    doc = json.loads((VECTORS / "1.7" / "capture.json").read_text(encoding="utf-8"))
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
    with pytest.warns(UserWarning, match="not signed"):
        assert shape.load(tmp_path / "safe.shape").capture["mode"] == "safe"
    with pytest.warns(UserWarning, match="not signed"):
        assert shape.load(tmp_path / "full.shape").capture["mode"] == "full"


def test_capture_defaults_are_versioned_in_both_publications() -> None:
    schemas = all_schemas()
    index = schemas["index.json"]["commands"]["profile"]
    capture = schemas[index["request"]]["properties"]["args"]["properties"]["capture"]
    assert index["args"]["capture"] == capture["x-since"] == "1.4"
    assert (
        index["defaults_since"]["capture"]
        == capture["x-defaults-since"]
        == {
            "1.0": "full",
            "1.7": "safe",
        }
    )
