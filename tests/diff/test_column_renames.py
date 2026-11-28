"""Explicit rename pairs and the default output captured on main before the feature."""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import asdict
from pathlib import Path
from typing import Any

import pyarrow as pa  # type: ignore[import-untyped]
import pytest
from jsonschema import Draft202012Validator  # type: ignore[import-untyped]

import shape
from shape.bridge.core import Bridge
from shape.capture import capture_rows
from shape.cli.main import main
from shape.drift import compare

run_cli: Callable[[list[str]], int] = main

# Captured on origin/main at aebc9fb, with temporary paths replaced by ${DIR}.
GOLDEN = Path(__file__).with_name("column_renames_default.json")
SCHEMA = Path(__file__).resolve().parents[2] / "src/shape/schemas/shape-diff-result-v1.schema.json"
VALUES = ["new"] * 80 + ["paid"] * 20
MAP = {"orders": {"old": "new"}}


def profile(**columns: Any) -> Any:
    return shape.profile(pa.table(columns), name="orders")


def fixture_pair(case: str) -> tuple[Any, Any]:
    before = profile(old=VALUES)
    if case == "rename":
        return before, profile(new=VALUES)
    if case == "distribution":
        return before, profile(old=["new"] * 20 + ["paid"] * 80)
    return before, before


def artifacts(tmp_path: Path, before: Any, after: Any) -> tuple[str, str]:
    paths = tmp_path / "before.shape", tmp_path / "after.shape"
    for prof, path in zip((before, after), paths, strict=True):
        shape.save(prof, path, capture="full")
    return str(paths[0]), str(paths[1])


def default_output(case: str, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> dict[str, Any]:
    before, after = fixture_pair(case)
    first, second = artifacts(tmp_path, before, after)
    assert run_cli(["diff", first, second]) == 0
    terminal = capsys.readouterr()
    output = tmp_path / "result.json"
    assert run_cli(["diff", first, second, "--json", str(output)]) == 0
    file_mode = capsys.readouterr()
    bridge = Bridge(tmp_path / "jobs")

    def normalize(value: str) -> str:
        return value.replace(first, "${DIR}/before.shape").replace(second, "${DIR}/after.shape")

    args = {"before": first, "after": second}
    return {
        "stdout": terminal.out,
        "stderr": normalize(terminal.err),
        "file_stdout": file_mode.out,
        "file_stderr": normalize(file_mode.err),
        "json": output.read_bytes().decode("utf-8"),
        "python": json.dumps(shape.diff(before, after).to_dict(), ensure_ascii=False),
        "bridge": [
            json.dumps(
                bridge.handle({"api_version": f"1.{minor}", "command": "diff", "args": args})
            )
            .replace(first.replace("\\", "\\\\"), "${DIR}/before.shape")
            .replace(second.replace("\\", "\\\\"), "${DIR}/after.shape")
            for minor in range(8)
        ],
    }


@pytest.mark.parametrize("case", ["rename", "distribution", "unchanged"])
def test_default_diff_bytes(case: str, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    expected = json.loads(GOLDEN.read_text(encoding="utf-8"))[case]
    assert default_output(case, tmp_path, capsys) == expected


def test_rename_and_type_change() -> None:
    before, after = fixture_pair("rename")
    assert {c["kind"] for c in shape.diff(before, after).changes} == {
        "column_removed",
        "column_added",
    }
    (rename,) = shape.diff(before, after, renames=MAP).changes
    assert (rename["kind"], rename["column"], rename["renamed_from"], rename["class"]) == (
        "column_renamed",
        "new",
        "old",
        "additive",
    )
    result = shape.diff(before, profile(new=[1, 2] * 50), renames=MAP)
    expected = shape.diff(before, profile(old=[1, 2] * 50)).changes
    assert "dtype_change" in {c["kind"] for c in expected}
    assert result.changes == [rename] + [
        {**c, "column": "new", "renamed_from": "old"} for c in expected
    ]
    assert all(c["column"] == "new" and c["renamed_from"] == "old" for c in result.changes)
    assert result.fails("breaking")
    Draft202012Validator(json.loads(SCHEMA.read_text(encoding="utf-8"))).validate(
        result.to_dict(semver=True)
    )


def test_rename_and_distribution_change() -> None:
    before, after = fixture_pair("distribution")
    shifted = profile(new=["new"] * 20 + ["paid"] * 80)
    expected = shape.diff(before, after).changes
    assert "category_shift" in {c["kind"] for c in expected}
    found = shape.diff(before, shifted, renames=MAP).changes
    assert [c for c in found if c["kind"] != "column_renamed"] == [
        {**c, "column": "new", "renamed_from": "old"} for c in expected
    ]


@pytest.mark.parametrize("targets", [("c", "d"), ("b", "a")])
def test_two_renames_in_one_table(targets: tuple[str, str]) -> None:
    before = profile(a=VALUES, b=[1, 2] * 50)
    after = profile(**{targets[0]: VALUES, targets[1]: [1, 2] * 50})
    changes = shape.diff(
        before, after, renames={"orders": dict(zip(("a", "b"), targets, strict=True))}
    ).changes
    assert [(c["kind"], c["renamed_from"], c["column"]) for c in changes] == [
        ("column_renamed", "a", targets[0]),
        ("column_renamed", "b", targets[1]),
    ]


@pytest.mark.parametrize(
    ("renames", "entry"),
    [
        ({"missing": {"old": "new"}}, "missing.old=new"),
        ({"orders": {"missing": "new"}}, "orders.missing=new"),
        ({"orders": {"old": "missing"}}, "orders.old=missing"),
        ({"orders": {"old": []}}, "orders.old=[]"),
    ],
)
def test_unknown_map_entries(renames: Any, entry: str) -> None:
    before, after = fixture_pair("rename")
    with pytest.raises(ValueError, match="rename") as exc:
        shape.diff(before, after, renames=renames)
    assert entry in str(exc.value)


def test_dataset_rename_and_planned_change() -> None:
    table = pa.table({"old": VALUES})
    baseline = shape.profile({"orders": table, "other": table})
    current = shape.profile({"orders": table.rename_columns(["new"]), "other": table})
    result = shape.diff(
        baseline,
        current,
        renames=MAP,
        on="2026-11-18",
        planned=[
            {
                "id": "rename-order-status",
                "column": "orders.new",
                "kinds": ["column_renamed"],
                "until": "2026-12-01",
                "action": "expect",
                "reason": "External modeling update",
            }
        ],
    )
    (change,) = result.changes
    assert change["column"] == "orders.new" and change["renamed_from"] == "old"
    assert change["planned"] == {"id": "rename-order-status", "action": "expect"}
    assert not result.drifted


def test_placeholder_rate_uses_renamed_baseline() -> None:
    before = profile(old=["Chicago"] * 100)
    after = profile(new=["Chicago"] * 50 + ["unknown"] * 50)
    unchanged_name = profile(old=["Chicago"] * 50 + ["unknown"] * 50)
    expected = next(
        c for c in shape.diff(before, unchanged_name).changes if c["kind"] == "placeholder_surge"
    )
    actual = next(
        c
        for c in shape.diff(before, after, renames=MAP).changes
        if c["kind"] == "placeholder_surge"
    )
    assert (actual["column"], actual["renamed_from"], actual["baseline"], actual["current"]) == (
        "new",
        "old",
        expected["baseline"],
        expected["current"],
    )


def test_cli_repeatable_flag_and_usage_error(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    before = profile(a=VALUES, b=[1, 2] * 50)
    after = profile(b=VALUES, a=[1, 2] * 50)
    args = ["diff", *artifacts(tmp_path, before, after)]
    assert run_cli([*args, "--rename", "orders.a=b", "--rename", "orders.b=a"]) == 0
    assert [c["kind"] for c in json.loads(capsys.readouterr().out)["changes"]] == [
        "column_renamed",
        "column_renamed",
    ]
    assert run_cli([*args, "--rename", "orders.a=missing"]) == 2
    assert "orders.a=missing" in capsys.readouterr().err


def test_compare_and_document_cli(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    before, after = (capture_rows([{key: 1}, {key: 2}]).to_dict() for key in ("old", "new"))
    paths = [tmp_path / name for name in ("before.json", "after.json")]
    for path, doc in zip(paths, (before, after), strict=True):
        path.write_text(json.dumps(doc), encoding="utf-8")
    args = ["diff", *map(str, paths)]
    assert run_cli(args) == 0
    assert json.loads(capsys.readouterr().out) == [asdict(c) for c in compare(before, after)]
    (change,) = compare(before, after, renames={"table": {"old": "new"}})
    assert change.to_change()["renamed_from"] == "old"
    assert run_cli([*args, "--rename", "table.old=new"]) == 0
    assert json.loads(capsys.readouterr().out) == [asdict(change)]
    assert run_cli([*args, "--rename", "table.old=missing"]) == 2
    assert "table.old=missing" in capsys.readouterr().err
