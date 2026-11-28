"""Validate JSON from the dictionary and diff CLI commands and the bridge diff command."""

from __future__ import annotations

import json
from collections.abc import Callable
from importlib.resources import files
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator  # type: ignore[import-untyped]

import shape
from shape.bridge.core import Bridge
from shape.cli.main import main

run_cli: Callable[[list[str]], int] = main


def load_schema(filename: str) -> Draft202012Validator:
    schema = json.loads(files("shape").joinpath("schemas", filename).read_text("utf-8"))
    Draft202012Validator.check_schema(schema)
    return Draft202012Validator(schema)


@pytest.fixture(scope="module")
def validator() -> Draft202012Validator:
    return load_schema("shape-diff-result-v1.schema.json")


@pytest.fixture
def profiles(tmp_path: Path) -> tuple[Path, Path, Path]:
    base = tmp_path / "base.shape"
    safe = tmp_path / "safe.shape"
    current = tmp_path / "current.shape"
    original = shape.profile(
        [
            {"email": f"user{i}@example.test", "units": 1 + i % 2, "amount": i * 1.5}
            for i in range(80)
        ],
        name="orders",
    )
    updated = shape.profile(
        [
            {"email": f"account-{i}", "qty": 8 + i % 2, "extra": "x", "amount": i * 1.5}
            for i in range(80)
        ],
        name="orders",
    )
    shape.save(original, base, capture="full")
    shape.save(original, safe, capture="safe")
    shape.save(updated, current, capture="full")
    return base, safe, current


@pytest.fixture
def project(tmp_path: Path) -> Path:
    path = tmp_path / "shape.yml"
    path.write_text(
        """\
format: shape-project
version: 1
sources:
  orders:
    path: orders.csv
    baseline: {kind: pinned, artifact: base.shape}
    columns:
      units:
        owner: inventory
        annotations: {unit: item}
""",
        encoding="utf-8",
    )
    return path


@pytest.mark.parametrize("with_project", [False, True])
def test_dictionary_json(
    profiles: tuple[Path, Path, Path], tmp_path: Path, project: Path, with_project: bool
) -> None:
    base, safe, _ = profiles
    report = tmp_path / "dictionary.json"
    profile_path = base if with_project else safe
    flags = ["--project", str(project), "--examples"] if with_project else ["--no-project"]
    assert (
        run_cli(["dictionary", str(profile_path), "--format", "json", "-o", str(report), *flags])
        == 0
    )
    result = json.loads(report.read_text("utf-8"))
    columns = {column["name"]: column for column in result["tables"][0]["columns"]}
    assert result["source"] == ("orders" if with_project else None)
    assert columns["units"]["owner"] == ("inventory" if with_project else None)
    assert ("top_values" in columns["units"]) == with_project
    assert "top_values" not in columns["email"]
    load_schema("shape-data-dictionary-v1.schema.json").validate(result)


@pytest.mark.parametrize("case", ["unchanged", "drift", "safe"])
def test_profile_diff_json(
    validator: Draft202012Validator,
    profiles: tuple[Path, Path, Path],
    tmp_path: Path,
    case: str,
) -> None:
    base, safe, current = profiles
    before, after = {
        "unchanged": (base, base),
        "drift": (base, current),
        "safe": (safe, current),
    }[case]
    report = tmp_path / "diff.json"
    assert run_cli(["diff", str(before), str(after), "--no-project", "--json", str(report)]) == 0
    result = json.loads(report.read_text("utf-8"))
    assert result["drifted"] == (case != "unchanged")
    assert bool(result["changes"]) == (case != "unchanged")
    assert bool(result.get("not_evaluable")) == (case == "safe")
    validator.validate(result)


def test_planned_profile_diff_json(
    validator: Draft202012Validator,
    profiles: tuple[Path, Path, Path],
    tmp_path: Path,
    project: Path,
) -> None:
    _, _, current = profiles
    plan = tmp_path / "shape-changes.yml"
    plan.write_text(
        """\
format: shape-planned-changes
version: 1
changes:
  - id: renamed
    column: units
    kinds: [column_removed]
    until: 2026-12-01
    reason: Renamed units to qty
""",
        encoding="utf-8",
    )
    report = tmp_path / "diff.json"
    assert run_cli(
        [
            "diff", str(current), "--project", str(project), "--source", "orders",
            "--changes", str(plan),
            "--on", "2026-11-28", "--fail-on", "breaking", "--version-from", "1.2.3",
            "--json", str(report),
        ]
    ) == 1  # fmt: skip
    result = json.loads(report.read_text("utf-8"))
    assert result["planned"][0]["id"] == "renamed"
    assert result["failed"] is True
    assert result["semver"]["next_version"] == "2.0.0"
    assert result["project"]["baseline"]["kind"] == "pinned"
    assert any(change.get("owner") == "inventory" for change in result["changes"])
    validator.validate(result)


@pytest.mark.parametrize("drifted", [False, True])
def test_capture_diff_json(validator: Draft202012Validator, tmp_path: Path, drifted: bool) -> None:
    before, after = tmp_path / "a.json", tmp_path / "b.json"
    csv = tmp_path / "table.csv"
    csv.write_text("x,y\n1,a\n2,b\n", encoding="utf-8")
    assert run_cli(["capture", str(csv), "-o", str(before)]) == 0
    csv.write_text("x\n1\n2\n", encoding="utf-8")
    assert run_cli(["capture", str(csv), "-o", str(after)]) == 0
    report = tmp_path / "diff.json"
    assert (
        run_cli(["diff", str(before), str(after if drifted else before), "--json", str(report)])
        == 0
    )
    result = json.loads(report.read_text("utf-8"))
    assert isinstance(result, list) and bool(result) == drifted
    validator.validate(result)


@pytest.mark.parametrize(
    ("version", "drifted", "max_inline_bytes"),
    [("1.0", True, 100_000), ("1.2", False, 100_000), ("1.2", True, 1024)],
)
def test_bridge_diff_result(
    validator: Draft202012Validator,
    profiles: tuple[Path, Path, Path],
    tmp_path: Path,
    version: str,
    drifted: bool,
    max_inline_bytes: int,
) -> None:
    base, _, current = profiles
    response = Bridge(tmp_path / "jobs").handle(
        {
            "api_version": version,
            "command": "diff",
            "args": {"before": str(base), "after": str(current if drifted else base)},
            "options": {"max_inline_bytes": max_inline_bytes},
        }
    )
    assert response["ok"], response
    result = response["result"]
    assert result["drifted"] == drifted
    changes = result["changes"]
    assert isinstance(changes, dict) == (max_inline_bytes == 1024)
    validator.validate(result)
    if isinstance(changes, dict):
        changes = json.loads(Path(changes["path"]).read_text("utf-8"))
        validator.validate({**result, "changes": changes})
    assert len(changes) == result["change_count"]
    if drifted:
        assert any(change.get("redacted") for change in changes)
