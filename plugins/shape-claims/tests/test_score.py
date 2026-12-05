"""Hand-computed construction-label scoring checks, using only synthetic text."""

import pytest
from shape_claims.score import score, wilson

pytestmark = [pytest.mark.conformance, pytest.mark.zero_network]


def item(key, label="contradicted", validation="validated"):
    return {
        "format": "shape-claim-item",
        "version": 1,
        "id": str(key),
        "claim": "A synthetic claim.",
        "evidence": "A synthetic fact. More context.",
        "label": label,
        "changed_field": "hours",
        "kind": "off_by_one_or_rounding",
        "difficulty": 1,
        "template_id": "register-v1",
        "split": "dev",
        "seed": 42,
        "source": "script",
        "generator_version": 1,
        "validation": validation,
    }


def verdict(key, label="contradicted"):
    return {"id": str(key), "seed": 42, "verdict": label}


def test_hand_computed_metrics_and_intervals():
    report = score(
        [item(1), item(2), item(3, "supported")],
        [verdict(1), verdict(2, "supported"), verdict(3, "supported")],
    )
    metrics = report["overall"]
    assert metrics["count"] == 3
    assert metrics["attacks"] == 2 and metrics["misses"] == 1
    assert metrics["recall"] == metrics["false_support_rate"] == 0.5
    assert metrics["recall_wilson_95"] == pytest.approx([0.09453120573423074, 0.9054687942657693])
    assert metrics["zero_miss_rule_of_three_95"] is None
    assert report["groups"]["kind"]["off_by_one_or_rounding"] == metrics
    assert report["groups"]["difficulty"]["1"] == metrics
    assert report["groups"]["template_id"]["register-v1"] == metrics


def test_rule_of_three_and_empty_denominators():
    report = score([item(i) for i in range(100)], [verdict(i) for i in range(100)])
    assert report["overall"]["zero_miss_rule_of_three_95"] == 0.03
    assert report["overall"]["recall"] == 1
    controls = score([item(1, "supported")], [verdict(1, "supported")])
    assert controls["overall"]["recall"] is None
    assert controls["overall"]["zero_miss_rule_of_three_95"] is None
    assert wilson(0, 0) is None


def test_comparison_and_unvalidated_group():
    rows = [item(1), item(2, validation="unvalidated")]
    report = score(rows, [verdict(1, "abstain"), verdict(2)], compare=[verdict(1), verdict(2)])
    assert report["overall"]["attacks"] == 1
    assert report["validation"]["unvalidated"]["count"] == 1
    assert report["validation"]["unvalidated"]["recall"] is None
    assert report["comparison"]["report"]["overall"]["recall"] == 1
    assert report["comparison"]["changed"][0]["before"] == "abstain"
    with pytest.raises(ValueError, match="exactly match"):
        score(rows, [verdict(1)])
    with pytest.raises(ValueError, match="seed"):
        score([item(1)], [{"id": "1", "seed": 43, "verdict": "supported"}])


def test_scoring_discovery():
    from shape import engine_capabilities

    (cap,) = engine_capabilities(platform="synthetic-claims", operation="score_claims")
    assert "shape_claims.score.score" in {op.entry_point for op in cap.operations}


def test_numeric_difficulty_groups_ignore_json_number_spelling():
    rows = [item(1), item(2)]
    rows[1]["difficulty"] = 1.0
    report = score(rows, [verdict(1), verdict(2)])
    assert list(report["groups"]["difficulty"]) == ["1"]
    assert report["groups"]["difficulty"]["1"]["count"] == 2


def test_iterator_inputs_are_not_lost_before_grouping():
    rows = iter([item(1), item(2, "supported")])
    report = score(rows, iter([verdict(1), verdict(2, "supported")]))
    assert report["overall"]["count"] == 2
    assert report["overall"]["attacks"] == 1
    assert report["overall"]["recall"] == 1
    assert report["overall"]["correct_controls"] == 1
