"""Construction labels, independent streams and unchanged legacy output."""

import datetime as dt
import hashlib
import json

import pyarrow as pa
import pytest
from shape_claims.cli import ClaimsCommand
from shape_claims.corruptions import ClaimCorruption, ClaimPlan

from shape.chaos.groundtruth import Corruption, corrupt_tables, write_ground_truth
from shape.plugins import kit

pytestmark = [pytest.mark.conformance, pytest.mark.zero_network]


def facts():
    return {
        "facts": pa.table(
            {
                "id": [1, 2, 3, 4],
                "amount": [10, 20, 30, 40],
                "subject": ["a", "b", "c", "d"],
                "quantifier": ["all", "some", "none", "all"],
                "active": [True, False, True, False],
                "date": [dt.date(2026, 1, 10)] * 4,
            }
        )
    }


@pytest.mark.parametrize(
    "kind,column,difficulty,label",
    [
        ("value_swap", "amount", 1, "contradicted"),
        ("entity_swap", "subject", 1, "mismatched_evidence"),
        ("unit_or_magnitude", "amount", 1000, "contradicted"),
        ("off_by_one_or_rounding", "amount", 1, "contradicted"),
        ("quantifier_flip", "quantifier", 1, "contradicted"),
        ("negation", "active", 1, "contradicted"),
        ("stale_value", "date", 7, "outdated"),
    ],
)
def test_labels_and_determinism(kind, column, difficulty, label):
    source = facts()
    plan = ClaimPlan((ClaimCorruption(kind, "facts", column, difficulty=difficulty),))
    one = corrupt_tables(source, [], seed=42, claim_corruptor=plan)
    two = corrupt_tables(source, [], seed=42, claim_corruptor=plan)
    assert one.tables == two.tables
    assert json.dumps(one.records, sort_keys=True) == json.dumps(two.records, sort_keys=True)
    assert source == facts()
    assert len(one.records) == 4
    assert len({(r["table"], r["key"], r["column"]) for r in one.records}) == 4
    for record in one.records:
        assert record["scope"] == "row"
        assert record["label"] == label
        assert record["difficulty"] == difficulty
        assert record["before"] != record["after"]
        if kind.endswith("swap"):
            donor = record["source_row"]
            assert record["after"] == source["facts"][column][donor].as_py()
        if kind == "stale_value":
            assert record["after"] == "2026-01-03"


def test_independent_targets():
    first = ClaimCorruption("value_swap", "facts", "amount")
    second = ClaimCorruption("negation", "facts", "active")

    def run(specs):
        return corrupt_tables(facts(), [], seed=13, claim_corruptor=ClaimPlan(specs))

    alone = run((first,)).records
    for specs in [(first, second), (second, first)]:
        assert [r for r in run(specs).records if r["kind"] == first.kind] == alone


def test_legacy_bytes_unchanged(tmp_path):
    specs = [Corruption("negative_amounts", rate=1, table="facts", column="amount")]
    one = corrupt_tables(facts(), specs, seed=42)
    two = corrupt_tables(facts(), specs, seed=42, claim_corruptor=None)
    assert one.tables == two.tables
    assert (
        write_ground_truth(tmp_path / "one", one).read_bytes()
        == write_ground_truth(tmp_path / "two", two).read_bytes()
    )
    assert all("label" not in r and "difficulty" not in r for r in one.records)


def test_reject_overlap_and_no_op():
    spec = ClaimCorruption("negation", "facts", "active")
    with pytest.raises(ValueError, match="overlaps|one corruption"):
        corrupt_tables(facts(), [], seed=0, claim_corruptor=ClaimPlan((spec, spec)))
    with pytest.raises(ValueError, match="would not change"):
        corrupt_tables(
            {"facts": pa.table({"id": [1], "amount": [0]})},
            [],
            seed=0,
            claim_corruptor=ClaimPlan(
                (ClaimCorruption("unit_or_magnitude", "facts", "amount", difficulty=1000),)
            ),
        )


def test_command_conformance():
    kit.check_command(ClaimsCommand(), ["kinds"])


def test_capability_discovery():
    from shape import engine_capabilities

    capabilities = engine_capabilities(platform="synthetic-claims", operation="corrupt_claims")
    assert len(capabilities) == 1
    assert capabilities[0].distribution == "sqllocks-shape-claims"


def test_main_legacy_log_digest(tmp_path):
    # Captured from the unmodified main module at 7c2cd3f7.
    source = {"facts": pa.table({"id": [1, 2, 3, 4], "amount": [10, 20, 30, 40]})}
    outcome = corrupt_tables(
        source, [Corruption("negative_amounts", rate=1, table="facts", column="amount")], seed=42
    )
    data = write_ground_truth(tmp_path / "legacy.jsonl", outcome).read_bytes()
    assert hashlib.sha256(data).hexdigest() == (
        "5802e3c6430f445befc1dfe52cada4ba91e72a5a57576363ac93b4826a581260"
    )


def test_row_identity_cannot_be_corrupted():
    with pytest.raises(ValueError, match="immutable row key"):
        corrupt_tables(
            facts(),
            [],
            seed=42,
            claim_corruptor=ClaimPlan((ClaimCorruption("value_swap", "facts", "id"),)),
        )


@pytest.mark.parametrize("field", ["rate", "difficulty"])
def test_boolean_is_not_a_numeric_control(field):
    with pytest.raises(ValueError, match="finite"):
        ClaimCorruption("negation", "facts", "active", **{field: True})


def test_log_records_arrow_precision_and_rejects_rounded_no_op():
    source = {"facts": pa.table({"id": [1, 2], "amount": pa.array([1, 2], type=pa.float32())})}
    plan = ClaimPlan((ClaimCorruption("unit_or_magnitude", "facts", "amount", difficulty=1.03),))
    outcome = corrupt_tables(source, [], seed=42, claim_corruptor=plan)
    for record in outcome.records:
        assert record["after"] == outcome.tables["facts"]["amount"][record["row"]].as_py()
    large = {"facts": pa.table({"id": [1], "amount": pa.array([1e10], type=pa.float32())})}
    with pytest.raises(ValueError, match="Arrow conversion would not change"):
        corrupt_tables(
            large,
            [],
            seed=42,
            claim_corruptor=ClaimPlan(
                (ClaimCorruption("off_by_one_or_rounding", "facts", "amount"),)
            ),
        )


def test_corruption_preserves_schema_and_provenance_metadata():
    schema = pa.schema(
        [
            pa.field("id", pa.int64(), nullable=False),
            pa.field(
                "amount", pa.float64(), nullable=False, metadata={b"unit": b"synthetic-hours"}
            ),
        ],
        metadata={b"provenance": b"synthetic-fixture"},
    )
    table = pa.Table.from_pylist([{"id": 1, "amount": 10}], schema=schema)
    outcome = corrupt_tables(
        {"facts": table},
        [],
        seed=42,
        claim_corruptor=ClaimPlan((ClaimCorruption("off_by_one_or_rounding", "facts", "amount"),)),
    )
    assert outcome.tables["facts"].schema.equals(schema, check_metadata=True)


def test_swap_pairs_do_not_strand_repeated_values():
    table = pa.table({"id": [0, 1, 2, 3], "subject": ["a", "a", "b", "c"]})
    plan = ClaimPlan((ClaimCorruption("value_swap", "facts", "subject"),))
    result = corrupt_tables({"facts": table}, [], seed=4, claim_corruptor=plan)
    assert len(result.records) == 4
    assert sorted(result.tables["facts"]["subject"].to_pylist()) == ["a", "a", "b", "c"]
    assert all(row["before"] != row["after"] for row in result.records)
    by_row = {row["row"]: row for row in result.records}
    assert all(by_row[row["source_row"]]["source_row"] == row["row"] for row in result.records)


def test_decimal_values_and_binary_keys_round_trip_through_ground_truth(tmp_path):
    from decimal import Decimal

    table = pa.table({"id": [b"a", b"b"], "value": [Decimal("1.23"), Decimal("4.56")]})
    plan = ClaimPlan((ClaimCorruption("value_swap", "facts", "value"),))
    result = corrupt_tables({"facts": table}, [], seed=4, claim_corruptor=plan)
    path = write_ground_truth(tmp_path / "ground-truth.jsonl", result)
    records = [json.loads(line) for line in path.read_text().splitlines()][1:]
    assert [(r["key"], r["before"], r["after"]) for r in records] == [
        ("61", "1.23", "4.56"),
        ("62", "4.56", "1.23"),
    ]
