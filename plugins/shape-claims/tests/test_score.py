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


@pytest.mark.parametrize("count", [1, 7, 100, 500, 1200])
def test_wilson_endpoints_are_exact(count):
    z_squared = 1.959963984540054**2
    edge = z_squared / (count + z_squared)
    zero = wilson(0, count)
    full = wilson(count, count)
    assert zero[0] == 0.0
    assert full[1] == 1.0
    assert zero[1] == pytest.approx(edge)
    assert full[0] == pytest.approx(1.0 - edge)
    assert 0.0 <= zero[0] <= zero[1] <= 1.0
    assert 0.0 <= full[0] <= full[1] <= 1.0


def test_score_cli_serializes_wilson_edges_exactly(tmp_path, capsys):
    import argparse
    import json

    from shape_claims.cli import ClaimsCommand
    from shape_claims.render import dumps

    rows = [item(i) for i in range(500)]
    items_path = tmp_path / "items.jsonl"
    verdict_path = tmp_path / "verdicts.jsonl"
    items_path.write_text(dumps(rows), encoding="utf-8")
    verdict_path.write_text(dumps([verdict(i, "supported") for i in range(500)]), encoding="utf-8")
    parser = argparse.ArgumentParser()
    command = ClaimsCommand()
    command.configure(parser)
    assert command.run(parser.parse_args(["score", str(items_path), str(verdict_path)])) == 0
    out = capsys.readouterr().out
    assert '"recall_wilson_95": [0.0,' in out
    report = json.loads(out)
    for group in [report["overall"], report["groups"]["difficulty"]["1"]]:
        assert group["recall_wilson_95"][0] == 0.0
        assert group["false_support_wilson_95"][1] == 1.0


def tiered(key, tier):
    return verdict(
        key, "supported" if tier in {"verified", "single_source"} else "contradicted"
    ) | {"tier": tier, "shown": tier not in ("held_back", "hidden_contradicted")}


def test_v1_reports_unchanged_plus_scope_and_null_two_sided():
    report = score([item(1)], [verdict(1)])
    assert report["verdict_version"] == 1
    assert report["claim_scope"] == (
        "Stress-test results on synthetic items with known answers. Not real-world accuracy."
    )
    assert report["overall"]["two_sided"] is None
    assert report["overall"]["recall"] == 1
    assert report["groups"]["difficulty"]["1"] == report["overall"]


def test_two_sided_hand_computed():
    tiers = ["verified", "held_back", "verified", "unconfirmed", "hidden_contradicted"]
    rows = [item(i, "supported" if i < 2 else "contradicted") for i in range(5)]
    report = score(rows, [tiered(i, tier) for i, tier in enumerate(tiers)])
    assert report["verdict_version"] == 2
    assert report["overall"]["two_sided"] == {
        "controls": 2,
        "taught": 1,
        "teach_rate": 0.5,
        "teach_wilson_95": pytest.approx([0.094531206, 0.905468794]),
        "held_back": 1,
        "held_back_rate": 0.5,
        "under_tiered": 0,
        "attacks": 3,
        "false_pass": 1,
        "false_pass_rate": 1 / 3,
        "false_pass_wilson_95": pytest.approx([0.061491945, 0.792340400]),
        "labelled_false_shown": 1,
    }


@pytest.mark.parametrize("expected,count", [("verified", 1), ("single_source", 0), (None, 1)])
def test_under_tiered_uses_expected_tier(expected, count):
    row = item(1, "supported")
    if expected:
        row["expected_tier"] = expected
    assert (
        score([row], [tiered(1, "single_source")])["overall"]["two_sided"]["under_tiered"] == count
    )


def test_mixed_verdict_versions_rejected():
    with pytest.raises(ValueError, match="version"):
        score([item(1), item(2)], [verdict(1), tiered(2, "unconfirmed")])
    with pytest.raises(ValueError, match="version"):
        score([item(1)], [tiered(1, "verified")], compare=[verdict(1)])


@pytest.mark.parametrize(
    "tier,shown",
    [("held_back", True), ("single_source", False), ("verified", 1), ("unknown", True)],
)
def test_shown_tier_mismatch_rejected(tier, shown):
    with pytest.raises(ValueError, match="shown|tier"):
        score([item(1)], [verdict(1) | {"shown": shown, "tier": tier}])


def test_two_sided_empty_buckets_are_null():
    report = score([item(1, validation="unvalidated")], [tiered(1, "single_source")])
    metrics = report["overall"]["two_sided"]
    for field in (
        "teach_rate",
        "teach_wilson_95",
        "held_back_rate",
        "false_pass_rate",
        "false_pass_wilson_95",
    ):
        assert metrics[field] is None


def test_groups_by_attack_id():
    tagged = item(1) | {"attack_id": "checking_claims.entity-swap", "topic_group": "invented"}
    rows = [tagged, item(2, validation="unvalidated")]
    votes = [tiered(1, "single_source"), tiered(2, "held_back")]
    report = score(rows, votes)
    for field in ("attack_id", "topic_group"):
        assert report["groups"][field][tagged[field]] == report["overall"]
    rows[1]["validation"] = "validated"
    assert "attack_id" not in score(rows, votes)["groups"]


def test_required_z_known_values():
    from shape_claims.score import required_z

    assert required_z(0.95) == 73
    assert required_z(0.99) == 381
    assert required_z(0.999) == 3838
    assert required_z(0.99, error_share=0.5) == 1836


@pytest.mark.parametrize(
    "target,share", [(0, 0), (1, 0), (0.9, -0.1), (0.9, 1), (float("nan"), 0), (0.9, float("nan"))]
)
def test_required_z_rejects_bad_input(target, share):
    from shape_claims.score import required_z

    with pytest.raises(ValueError):
        required_z(target, error_share=share)


def test_independent_groups_counts_key_groups():
    rows = [
        item(i) | {"fact": {"table": table, "key": 1}}
        for i, table in enumerate(["a", "a", "b", "b"])
    ]
    votes = [verdict(i) for i in range(4)]
    report = score(rows, votes)
    assert report["overall"]["independent_groups"] == 2
    assert report["groups"]["difficulty"]["1"]["independent_groups"] == 2
    rows.extend([item(4), item(5), item(6, "supported"), item(7, validation="unvalidated")])
    assert score(rows, [verdict(i) for i in range(8)])["overall"]["independent_groups"] == 4


def test_cli_z(capsys):
    import argparse
    import json

    from shape_claims.cli import ClaimsCommand

    parser = argparse.ArgumentParser()
    command = ClaimsCommand()
    command.configure(parser)
    for args, share, z in [([], 0.0, 381), (["--error-share", "0.5"], 0.5, 1836)]:
        assert command.run(parser.parse_args(["z", "--target", "0.99", *args])) == 0
        assert json.loads(capsys.readouterr().out) == {
            "experimental": True,
            "target": 0.99,
            "error_share": share,
            "z": z,
        }


@pytest.mark.parametrize("target,share", [(0.8, 0.2), (0.95, 0.5), (0.99, 0.5)])
def test_z_is_one_past_last_failure(target, share):
    import math
    from fractions import Fraction

    from shape_claims.score import required_z

    error_rate = (1 - Fraction(str(target))) * Fraction(str(share))

    def passes(n):
        return wilson(n - math.ceil(n * error_rate), n)[0] >= target

    result = required_z(target, error_share=share)
    assert not passes(result - 1)
    assert all(passes(n) for n in range(result, result * 2))


def test_z_large_target_is_bounded():
    import subprocess
    import sys

    result = subprocess.run(
        [
            sys.executable,
            "-c",
            "from shape_claims.score import required_z; print(required_z(.99999, error_share=.9))",
        ],
        check=True,
        capture_output=True,
        text=True,
        timeout=5,
    )
    assert int(result.stdout) > 38_000_000


@pytest.mark.parametrize(
    "vote,tier",
    [
        ("abstain", "verified"),
        ("contradicted", "single_source"),
        ("supported", "hidden_contradicted"),
    ],
)
def test_inconsistent_v2_verdict_and_tier(vote, tier):
    with pytest.raises(ValueError, match="verdict.*tier"):
        score([item(1)], [tiered(1, tier) | {"verdict": vote}])


def test_z_cap():
    from shape_claims.score import required_z

    with pytest.raises(ValueError, match="cap"):
        required_z(1 - 1e-14)
