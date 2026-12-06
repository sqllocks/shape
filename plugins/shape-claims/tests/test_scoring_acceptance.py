"""Offline end-to-end acceptance of claim-verification scoring.

Independent expectations follow docs/plugins/claims.md#experimental-verdict-scoring.
The label-coverage assertion deliberately exposes any unproducible shipped label.
"""

from __future__ import annotations

import collections
import datetime as dt
import importlib.util
import json
import math
import socket
from pathlib import Path
from statistics import NormalDist

import pytest
from shape_claims.corruptions import KINDS
from shape_claims.render import LABELS, dumps
from shape_claims.splits import canaries

pytestmark = [pytest.mark.conformance, pytest.mark.zero_network]

EXAMPLE = Path(__file__).parents[1] / "examples/scoring_acceptance.py"
SPEC = importlib.util.spec_from_file_location("claims_acceptance_example", EXAMPLE)
assert SPEC is not None and SPEC.loader is not None
acceptance = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(acceptance)


def _blocked(*args, **kwargs):
    raise AssertionError("network forbidden in claim scoring acceptance")


@pytest.fixture(scope="module")
def run(tmp_path_factory):
    with pytest.MonkeyPatch.context() as patch:
        for target, name in (
            (socket.socket, "connect"),
            (socket.socket, "connect_ex"),
            (socket, "create_connection"),
            (socket, "getaddrinfo"),
        ):
            patch.setattr(target, name, _blocked)
        directory = tmp_path_factory.mktemp("claims-acceptance")
        items, verdicts, scores, comparison = acceptance.write_run(directory)
        yield directory, items, verdicts, scores, json.loads(comparison)


def _buckets(items):
    yield "overall", items
    for dimension in ("kind", "difficulty", "template_id", "attack_id", "topic_group"):
        groups = collections.defaultdict(list)
        for item in items:
            value = item[dimension]
            key = format(value, "g") if dimension == "difficulty" else value
            groups[key].append(item)
        for key, rows in sorted(groups.items()):
            yield f"{dimension}/{key}", rows


def _interval(successes, n):
    # Solve the score-test quadratic, rather than calling/copying scorer.wilson.
    if n == 0:
        return None
    z2 = NormalDist().inv_cdf(0.975) ** 2
    discriminant = z2**2 + 4 * z2 * successes * (1 - successes / n)
    a = 2 * successes + z2
    b = 2 * (n + z2)
    return [max(0, (a - math.sqrt(discriminant)) / b), min(1, (a + math.sqrt(discriminant)) / b)]


def _expected(rows, verdicts):
    attacks = [row for row in rows if row["label"] != "supported"]
    controls = [row for row in rows if row["label"] == "supported"]
    n = len(attacks)
    correct = sum(verdicts[row["id"]] == row["label"] for row in attacks)
    false_support = sum(verdicts[row["id"]] == "supported" for row in attacks)
    return {
        "count": len(rows),
        "two_sided": None,
        "independent_groups": len({(row["fact"]["table"], row["fact"]["key"]) for row in attacks}),
        "attacks": n,
        "correct": correct,
        "misses": n - correct,
        "false_support_count": false_support,
        "recall": correct / n if n else None,
        "false_support_rate": false_support / n if n else None,
        "recall_wilson_95": _interval(correct, n),
        "false_support_wilson_95": _interval(false_support, n),
        "zero_miss_rule_of_three_95": min(1, 3 / n) if n and correct == n else None,
        "supported_controls": len(controls),
        "correct_controls": sum(verdicts[row["id"]] == "supported" for row in controls),
    }


def _actual_bucket(report, name):
    if name == "overall":
        return report[name]
    dimension, key = name.split("/", 1)
    return report["groups"][dimension][key]


def test_reference_engines_and_every_scoring_bucket(run):
    _, items, engines, scores, _ = run
    assert len(items) == 2000
    assert len({item["id"] for item in items}) == 2000
    noise = acceptance.noise_ids(items)
    assert len(noise) == 200
    assert noise == acceptance.noise_ids(list(reversed(items)))
    assert engines == acceptance.engines(list(reversed(items)))
    for name, records in engines.items():
        assert all(set(row) == {"id", "seed", "verdict"} and row["seed"] == 42 for row in records)
        verdicts = {row["id"]: row["verdict"] for row in records}
        for item in items:
            truth = item["label"]
            wrong = "contradicted" if truth == "supported" else "supported"
            expected_verdict = {
                "always_supported": "supported",
                "oracle": truth,
                "inverted": wrong,
                "noisy_oracle": wrong if item["id"] in noise else truth,
            }[name]
            assert verdicts[item["id"]] == expected_verdict, (name, item["id"])
        report = json.loads(scores[name])
        assert report["validation"] == {
            "validated": {"count": 2000},
            "unvalidated": {
                "count": 0,
                "recall": None,
                "false_support_rate": None,
                "reason": "Construction labels have not been validated for this text.",
            },
        }
        buckets = dict(_buckets(items))
        assert set(report["groups"]) == {
            "kind",
            "difficulty",
            "template_id",
            "attack_id",
            "topic_group",
        }
        for dimension, groups in report["groups"].items():
            assert set(groups) == {
                key.split("/", 1)[1] for key in buckets if key.startswith(dimension + "/")
            }
        for bucket, rows in buckets.items():
            actual = _actual_bucket(report, bucket)
            expected = _expected(rows, verdicts)
            assert set(actual) == set(expected), (name, bucket)
            for field, value in expected.items():
                target = (
                    pytest.approx(value, rel=1e-12, abs=1e-12) if isinstance(value, list) else value
                )
                assert actual[field] == target, (
                    name,
                    bucket,
                    field,
                    actual[field],
                    value,
                )
            n = expected["attacks"]
            controls = expected["supported_controls"]
            if name == "always_supported":
                if n:
                    assert actual["false_support_rate"] == 1, bucket
                if controls:
                    assert actual["correct_controls"] / controls == 1, bucket
            elif name == "oracle":
                if n:
                    assert actual["recall"] == 1 and actual["false_support_rate"] == 0, bucket
                    assert n >= 30
                    assert actual["zero_miss_rule_of_three_95"] == 3 / n, bucket
                if controls:
                    assert actual["correct_controls"] / controls == 1, bucket
            elif name == "inverted":
                if n:
                    assert actual["recall"] == 0, bucket
                if controls:
                    assert actual["correct_controls"] / controls == 0, bucket
        correct_total = sum(verdicts[row["id"]] == row["label"] for row in items)
        if name == "noisy_oracle":
            assert correct_total == 1800
            observed = report["overall"]["recall"]
            low, high = report["overall"]["recall_wilson_95"]
            assert low <= observed <= high
            assert low <= 0.9 <= high
        print(json.dumps({"engine": name, "overall": report["overall"]}, sort_keys=True))


def test_claim_labels_follow_recorded_facts(run):
    from shape import engine_capabilities

    operations = {
        op.name
        for capability in engine_capabilities(platform="synthetic-claims")
        for op in capability.operations
    }
    assert {
        "corrupt_claims",
        "render_claims",
        "structure_claims",
        "omit_claim_fact",
        "score_claims",
        "partition_claims",
        "claim_difficulty",
        "ontology_claims",
    } <= operations
    _, items, _, _, _ = run
    for item in items:
        log = item["log"]
        evidence = item.get("structure")
        key = item["fact"]["key"]
        original = {
            "swapped": 10 + key,
            "magnitude": float(20 + key),
            "offset": 30 + key,
            "quantifier": ("all", "some", "none")[key % 3] if key < 198 else "all",
            "enabled": bool(key % 2),
            "as_of": (dt.date(2025, 1, 1) + dt.timedelta(days=key)).isoformat(),
        }
        field = item["fact"]["field"]
        value = original[field]
        assert item["fact"]["value"] == str(value)
        subject = f"synthetic-subject-{key} [record {key}]"
        assert item["fact"]["subject"] == subject
        claim_subject = subject
        claim_value = value
        if log:
            if log["kind"] == "entity_swap":
                donor = log["source_key"]
                claim_subject = f"synthetic-subject-{donor} [record {donor}]"
            else:
                claim_value = log["after"]
        if item["template_id"] == "register-v1":
            claim_prefix = f"The {field} for {claim_subject} is {claim_value}"
            evidence_prefix = f"The synthetic register records {subject}. Its {field} is {value}"
        else:
            assert item["template_id"] == "fact-v1"
            claim_prefix = f"For {claim_subject}, {field} is {claim_value}"
            evidence_prefix = (
                f"This synthetic fact concerns {subject}. The recorded {field} is {value}"
            )
        assert item["claim"].startswith(claim_prefix)
        assert item["claim"][len(claim_prefix) :].startswith((".", " and "))
        if item["kind"] == "omitted_fact":
            assert log is None and item["label"] == "unsupported" and item["difficulty"] == 1
            assert item["claim"] == claim_prefix + "."
            marker = " " + item["canary"] if item["split"] == "sealed" else ""
            assert item["evidence"] == f"The synthetic register identifies record {key}." + marker
            assert field not in item["evidence"]
            assert evidence == {
                "omitted_fact": {
                    "fact": item["fact"],
                    "difficulty": 1,
                    "label": "unsupported",
                }
            }
            continue
        if evidence and evidence["distractor"]:
            other = evidence["distractor"]
            evidence_prefix = (
                f"The synthetic register identifies record {other['evidence_key']}. "
                f"Its {field} is {30 + other['evidence_key']}"
            )
        assert item["evidence"].startswith(evidence_prefix)
        assert item["evidence"][len(evidence_prefix) :].startswith((".", " and "))
        if evidence and evidence["partial_support"]:
            partial = evidence["partial_support"]
            assert partial["before"] == 2 + item["fact"]["key"]
            assert partial["after"] == partial["before"] + 1
            assert partial["supported_fact"] == item["fact"]
            assert item["claim"].endswith(f" and weeks for {subject} is {3 + key}.")
            assert f"The synthetic weeks for {subject} is {2 + key}." in item["evidence"]
            truth = "contradicted"
        elif evidence and evidence["distractor"]:
            other = evidence["distractor"]
            assert other["expected_key"] != other["evidence_key"]
            assert other["value"] == 30 + other["evidence_key"]
            truth = "mismatched_evidence"
        elif log:
            assert log["before"] != log["after"]
            assert log["key"] == item["fact"]["key"]
            assert log["difficulty"] == item["difficulty"]
            key, before, after = log["key"], log["before"], log["after"]
            if log["kind"] == "value_swap":
                assert before == 10 + key
                assert after == 10 + log["source_key"]
                assert log["source_key"] != key
            elif log["kind"] == "entity_swap":
                assert before == f"synthetic-subject-{key}"
                assert after == f"synthetic-subject-{log['source_key']}"
                assert item["fact"]["value"] == str(30 + key)
                assert log["source_key"] != key
            elif log["kind"] == "unit_or_magnitude":
                assert before == 20 + key
                assert after == before * 3
            elif log["kind"] == "off_by_one_or_rounding":
                assert before == 30 + key
                assert after == before + 3
            elif log["kind"] == "stale_value":
                assert dt.date.fromisoformat(before) == dt.date(2025, 1, 1) + dt.timedelta(days=key)
                assert dt.date.fromisoformat(after) == dt.date.fromisoformat(before) - dt.timedelta(
                    days=3
                )
            elif log["kind"] == "negation":
                assert before == bool(key % 2)
                assert after is not before
            elif log["kind"] == "quantifier_flip":
                assert before in {"all", "some", "none"}
                assert after == ("all" if before == "none" else "none")
            truth = (
                "outdated"
                if log["kind"] == "stale_value"
                else "mismatched_evidence"
                if log["kind"] == "entity_swap"
                else "contradicted"
            )
            assert log["label"] == truth
            if log["kind"] in {"unit_or_magnitude", "off_by_one_or_rounding", "stale_value"}:
                assert log["difficulty"] == 3
        else:
            truth = "supported"
        assert item["label"] == truth, item["id"]
        if evidence and evidence["multi_source"]:
            joined = evidence["multi_source"]
            assert joined["child_key"] == joined["parent_fact"]["key"] == [item["fact"]["key"]]
            assert joined["parent_fact"]["value"] == 5 + item["fact"]["key"]
            assert item["claim"].endswith(f" and its related roles has level {5 + key}.")
            assert (
                f"The related roles key [{key}] identifies synthetic-role-{key} "
                f"with level {5 + key}." in item["evidence"]
            )
        if evidence:
            assert len(evidence["padding"]) == 1
            assert evidence["padding"][0]["key"] != item["fact"]["key"]
    assert set(KINDS) <= {item["kind"] for item in items}


def test_comparison_lists_exactly_the_noise_set(run):
    _, items, engines, scores, comparison = run
    changed = comparison["comparison"]["changed"]
    assert {row["id"] for row in changed} == acceptance.noise_ids(items)
    assert len(changed) == 200
    noisy = {row["id"]: row["verdict"] for row in engines["noisy_oracle"]}
    truth = {row["id"]: row["label"] for row in items}
    assert changed == [
        {
            "id": key,
            "before": noisy[key],
            "after": truth[key],
            "label": truth[key],
            "validation": "validated",
        }
        for key in sorted(acceptance.noise_ids(items))
    ]
    oracle = json.loads(scores["oracle"])
    assert comparison["comparison"]["report"] == {
        field: oracle[field]
        for field in ("overall", "groups", "validation", "claim_scope", "verdict_version")
    }


def test_seed_replay_bytes_scores_and_split_extension(run, tmp_path):
    directory, items, _, scores, comparison = run
    replay = acceptance.write_run(tmp_path / "replay")
    assert (directory / "items.jsonl").read_bytes() == (
        tmp_path / "replay/items.jsonl"
    ).read_bytes()
    assert replay[2] == scores and json.loads(replay[3]) == comparison
    assert dumps(acceptance.generate(seed=43)) != dumps(items)
    extended = acceptance.generate(rows=240)
    splits = {(row["fact"]["table"], row["fact"]["key"]): row["split"] for row in extended}
    assert all(splits[(row["fact"]["table"], row["fact"]["key"])] == row["split"] for row in items)
    assert {row["split"] for row in items} == {"dev", "tune", "sealed"}
    for item in items:
        assert item["split"] in {"dev", "tune", "sealed"}
        assert ("canary" in item) == (item["split"] == "sealed")
        if "canary" in item:
            assert item["canary"] in item["evidence"]
    assert canaries(items) == sorted({row["canary"] for row in items if row["split"] == "sealed"})
    with pytest.raises(AssertionError, match="network forbidden"):
        socket.create_connection(("127.0.0.1", 1))


def test_bucket_diagnostics_and_noise_intervals(run):
    _, items, engines, scores, _ = run
    report = json.loads(scores["noisy_oracle"])
    verdicts = {row["id"]: row["verdict"] for row in engines["noisy_oracle"]}
    wide, excludes = [], []
    for name, rows in _buckets(items):
        metrics = _expected(rows, verdicts)
        counts = {
            key: metrics[key]
            for key in (
                "count",
                "attacks",
                "correct",
                "misses",
                "false_support_count",
                "supported_controls",
                "correct_controls",
            )
        }
        if len(rows) < 30 or 0 < metrics["attacks"] < 30:
            wide.append({"bucket": name, **counts})
        interval = _actual_bucket(report, name)["recall_wilson_95"]
        if interval is not None and not interval[0] <= 0.9 <= interval[1]:
            excludes.append(
                {"bucket": name, "n": metrics["attacks"], **counts, "interval": interval}
            )
    print(
        json.dumps(
            {
                "buckets_below_30": wide,
                "intervals_excluding_90_percent": excludes,
                "label_counts": dict(collections.Counter(row["label"] for row in items)),
                "missing_kinds": sorted(set(KINDS) - {row["kind"] for row in items}),
                "missing_labels": sorted(LABELS - {row["label"] for row in items}),
            },
            sort_keys=True,
        )
    )


def test_all_shipped_labels_are_generated(run):
    _, items, _, _, _ = run
    produced = {row["label"] for row in items}
    assert produced == LABELS, (
        f"generator cannot produce shipped labels: {sorted(LABELS - produced)}"
    )
    assert collections.Counter(row["label"] for row in items) == {
        "supported": 800,
        "contradicted": 700,
        "mismatched_evidence": 300,
        "outdated": 100,
        "unsupported": 100,
    }
