"""ISO date and timestamp claims through the CLI."""

import argparse
import datetime as dt
import json

import pyarrow as pa
import pytest
from shape_claims.cli import ClaimsCommand
from shape_claims.corruptions import ClaimCorruption, ClaimPlan
from shape_claims.render import dumps, render
from shape_claims.splits import partition

pytestmark = [pytest.mark.conformance, pytest.mark.zero_network]


def generate(tmp_path, doc):
    source = tmp_path / "facts.json"
    source.write_text(json.dumps(doc), encoding="utf-8")
    output = tmp_path / "items.jsonl"
    parser = argparse.ArgumentParser()
    command = ClaimsCommand()
    command.configure(parser)
    args = parser.parse_args(["generate", str(source), "-o", str(output), "--seed", "42"])
    return command.run(args), output


def document(kind, values):
    return {
        "format": "shape-claim-input",
        "version": 1,
        "tables": {
            "facts": [
                {"id": i, "subject": f"Synthetic {i}", "as_of": value}
                for i, value in enumerate(values)
            ]
        },
        "column_types": {"facts": {"as_of": kind}},
        "keys": {"facts": "id"},
        "subject_column": "subject",
        "corruptions": [
            {"kind": "stale_value", "table": "facts", "column": "as_of", "difficulty": 2}
        ],
    }


@pytest.mark.parametrize(
    ("kind", "strings", "values", "arrow_type"),
    [
        ("date", ["2026-01-10", None], [dt.date(2026, 1, 10), None], pa.date32()),
        (
            "timestamp",
            ["2026-01-10T10:30:00.123456", None],
            [dt.datetime(2026, 1, 10, 10, 30, 0, 123456), None],
            pa.timestamp("us"),
        ),
        (
            "timestamp",
            ["2026-01-10T10:30:00+02:00", "2026-01-10T09:00:00Z"],
            [
                dt.datetime(2026, 1, 10, 8, 30, tzinfo=dt.UTC),
                dt.datetime(2026, 1, 10, 9, tzinfo=dt.UTC),
            ],
            pa.timestamp("us", tz="UTC"),
        ),
    ],
)
def test_stale_claims_match_typed_python_input(tmp_path, kind, strings, values, arrow_type):
    status, output = generate(tmp_path, document(kind, strings))
    assert status == 0
    table = pa.table(
        {
            "id": list(range(len(values))),
            "subject": [f"Synthetic {i}" for i in range(len(values))],
            "as_of": pa.array(values, type=arrow_type),
        }
    )
    plan = ClaimPlan((ClaimCorruption("stale_value", "facts", "as_of", difficulty=2),))
    expected = partition(render({"facts": table}, plan, seed=42, subject_column="subject"))
    assert output.read_text(encoding="utf-8") == dumps(expected)
    assert {row["label"] for row in expected} == {"outdated"}
    assert all(row["log"]["before"] != row["log"]["after"] for row in expected)


@pytest.mark.parametrize(
    ("kind", "value"),
    [
        ("date", "2026-02-30"),
        ("date", 10),
        ("timestamp", "2026-01-10"),
        ("timestamp", "2026-01-10T10:30:00+00:99"),
        ("timestamp", "0001-01-01T00:00:00+01:00"),
    ],
)
def test_invalid_iso_value_reports_column_and_row(tmp_path, capsys, kind, value):
    status, output = generate(tmp_path, document(kind, [value]))
    assert status == 2
    assert f"facts.as_of row 1: expected ISO 8601 {kind}" in capsys.readouterr().err
    assert not output.exists()


def test_timestamp_column_cannot_mix_naive_and_offset_values(tmp_path, capsys):
    status, output = generate(
        tmp_path, document("timestamp", ["2026-01-10T10:30:00", "2026-01-10T10:30:00Z"])
    )
    assert status == 2
    assert "facts.as_of: cannot mix timestamps with and without offsets" in capsys.readouterr().err
    assert not output.exists()
