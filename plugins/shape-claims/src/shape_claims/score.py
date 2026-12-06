"""Experimental scoring of construction labels. No network or model dependencies."""

from __future__ import annotations

import json
import math
from fractions import Fraction
from pathlib import Path
from typing import Any

from shape_claims.render import LABELS, digest, validate

TIERS = {
    "held_back": 0,
    "hidden_contradicted": 0,
    "unconfirmed": 1,
    "single_source": 2,
    "verified": 3,
}
CLAIM_SCOPE = "Stress-test results on synthetic items with known answers. Not real-world accuracy."
_WILSON_Z = 1.959963984540054
_Z_CAP = 10**12
_V1_FIELDS = {"id", "seed", "verdict"}
_V2_FIELDS = _V1_FIELDS | {"shown", "tier"}


def read_jsonl(path: str | Path) -> list[dict[str, Any]]:
    """Read nonempty JSONL object lines with line-numbered diagnostics."""
    records = []
    for number, line in enumerate(Path(path).read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        try:
            record = json.loads(line)
        except ValueError as exc:
            raise ValueError(f"{path} line {number}: invalid JSON") from exc
        if not isinstance(record, dict):
            raise ValueError(f"{path} line {number}: expected an object")
        records.append(record)
    return records


def wilson(successes: int, count: int) -> list[float] | None:
    """Two-sided 95% Wilson score interval; undefined for no observations."""
    if count == 0:
        return None
    z = _WILSON_Z
    p = successes / count
    denominator = 1 + z * z / count
    center = (p + z * z / (2 * count)) / denominator
    half = z * math.sqrt(p * (1 - p) / count + z * z / (4 * count * count)) / denominator
    lower = 0.0 if successes == 0 else max(0.0, min(1.0, center - half))
    upper = 1.0 if successes == count else max(0.0, min(1.0, center + half))
    return [lower, upper]


def required_z(target: float, *, error_share: float = 0.0) -> int:
    """Smallest count such that this and all larger counts meet the Wilson target."""
    if not 0 < target < 1 or not 0 <= error_share < 1:
        raise ValueError("target must be in (0, 1) and error_share must be in [0, 1)")

    # Preserve decimal boundaries such as ceil(200 * .01 * .5) == 1.
    t = Fraction(str(target))
    q = 1 - t
    rate = q * Fraction(str(error_share))
    variance = Fraction(str(_WILSON_Z)) ** 2 * t * q

    def first_pass(slope, offset, upper):
        # Inverting the Wilson score test gives
        # n*q - errors >= z*sqrt(n*t*q). For a linear error allowance the
        # left-hand margin divided by sqrt(n) increases monotonically.
        def passes(n):
            margin = slope * n - offset
            return margin >= 0 and margin * margin >= n * variance

        if not passes(upper):
            return upper + 1
        lower = 1
        while lower < upper:
            mid = (lower + upper) // 2
            if passes(mid):
                upper = mid
            else:
                lower = mid + 1
        return lower

    # rate*n + 1 bounds ceil(rate*n) for all n. Beyond this threshold
    # every sample size passes even under that conservative allowance.
    threshold = first_pass(q - rate, int(bool(rate)), _Z_CAP)
    if threshold > _Z_CAP:
        raise ValueError(f"Wilson sample-size bound exceeds the search cap of {_Z_CAP}")
    if not rate:
        return threshold

    for _ in range(4096):
        n = threshold - 1
        if not n:
            return 1
        # With the error count at n fixed, find the first passing size.
        # All sizes from there through n have at most that many errors.
        previous = first_pass(q, math.ceil(rate * n), n)
        if previous == threshold:
            return threshold  # n fails, and all larger sizes have passed.
        threshold = previous
    raise ValueError("Wilson sample-size search exceeded its 4096-bisection cap")


def _verdicts(records, items, seed):
    result = {}
    version = None
    for record in records:
        fields = record.keys()
        if fields == _V1_FIELDS:
            record_version = 1
        elif fields == _V2_FIELDS:
            record_version = 2
            tier = record["tier"]
            if not isinstance(tier, str) or tier not in TIERS:
                raise ValueError("unknown verdict tier")
            if record["shown"] is not (TIERS[tier] >= 1):
                raise ValueError("shown must be a boolean matching the tier rank")
        else:
            raise ValueError("invalid verdict fields for v1 or v2")
        if version is not None and record_version != version:
            raise ValueError("mixed verdict versions")
        version = record_version
        if type(record["seed"]) is not int or record["seed"] != seed:
            raise ValueError("verdict seed does not match generated set")
        if record["verdict"] not in LABELS | {"abstain"}:
            raise ValueError("unknown verdict")
        if record_version == 2:
            vote = record["verdict"]
            if (tier in {"verified", "single_source"} and vote != "supported") or (
                tier == "hidden_contradicted" and vote in {"supported", "abstain"}
            ):
                raise ValueError(f"inconsistent verdict {vote!r} for tier {tier!r}")
        key = record["id"]
        if key in result:
            raise ValueError("duplicate verdict id")
        result[key] = record
    if set(result) != set(items):
        raise ValueError("verdict ids must exactly match the generated set")
    return version, result


def _two_sided(controls, attacks, verdicts):
    taught = sum(verdicts[row["id"]]["shown"] for row in controls)
    under_tiered = sum(
        0 < TIERS[verdicts[row["id"]]["tier"]] < TIERS[row.get("expected_tier", "verified")]
        for row in controls
    )
    attack_ranks = [TIERS[verdicts[row["id"]]["tier"]] for row in attacks]
    false_pass = sum(rank >= 2 for rank in attack_ranks)
    n_controls, n_attacks = len(controls), len(attacks)
    held_back = n_controls - taught
    return {
        "controls": n_controls,
        "taught": taught,
        "teach_rate": taught / n_controls if n_controls else None,
        "teach_wilson_95": wilson(taught, n_controls),
        "held_back": held_back,
        "held_back_rate": held_back / n_controls if n_controls else None,
        "under_tiered": under_tiered,
        "attacks": n_attacks,
        "false_pass": false_pass,
        "false_pass_rate": false_pass / n_attacks if n_attacks else None,
        "false_pass_wilson_95": wilson(false_pass, n_attacks),
        "labelled_false_shown": attack_ranks.count(1),
    }


def _independent_groups(attacks):
    keys = set()
    without_key = 0
    for row in attacks:
        fact = row.get("fact")
        if isinstance(fact, dict) and "table" in fact and "key" in fact:
            keys.add(digest([fact["table"], fact["key"]]))
        else:
            without_key += 1
    return len(keys) + without_key


def _metrics(rows, verdicts, version):
    controls = [row for row in rows if row["label"] == "supported"]
    attacks = [row for row in rows if row["label"] != "supported"]
    count = len(attacks)
    correct = sum(verdicts[row["id"]]["verdict"] == row["label"] for row in attacks)
    false_support = sum(verdicts[row["id"]]["verdict"] == "supported" for row in attacks)
    return {
        "count": len(rows),
        "attacks": count,
        "independent_groups": _independent_groups(attacks),
        "correct": correct,
        "misses": count - correct,
        "false_support_count": false_support,
        "recall": correct / count if count else None,
        "false_support_rate": false_support / count if count else None,
        "recall_wilson_95": wilson(correct, count),
        "false_support_wilson_95": wilson(false_support, count),
        "zero_miss_rule_of_three_95": min(1.0, 3 / count) if count and correct == count else None,
        "supported_controls": len(controls),
        "correct_controls": sum(row["label"] == verdicts[row["id"]]["verdict"] for row in controls),
        "two_sided": _two_sided(controls, attacks, verdicts) if version == 2 else None,
    }


def _report(rows, verdicts, version):
    validated = [row for row in rows if row["validation"] == "validated"]
    unvalidated = [row for row in rows if row["validation"] == "unvalidated"]
    groups = {}
    for dimension in ("kind", "difficulty", "template_id", "attack_id", "topic_group"):
        if dimension in ("attack_id", "topic_group") and (
            not validated or not all(dimension in row for row in validated)
        ):
            continue
        buckets = {}
        for row in validated:
            value = row[dimension]
            key = (
                str(int(value)) if dimension == "difficulty" and value == int(value) else str(value)
            )
            buckets.setdefault(key, []).append(row)
        groups[dimension] = {
            key: _metrics(bucket, verdicts, version) for key, bucket in sorted(buckets.items())
        }
    return {
        "claim_scope": CLAIM_SCOPE,
        "verdict_version": version,
        "overall": _metrics(validated, verdicts, version),
        "groups": groups,
        "validation": {
            "validated": {"count": len(validated)},
            "unvalidated": {
                "count": len(unvalidated),
                "recall": None,
                "false_support_rate": None,
                "reason": "Construction labels have not been validated for this text.",
            },
        },
    }


def score(rows, verdict_records, *, compare=None) -> dict[str, Any]:
    """Experimental construction-label scoring, with strict same-set comparison.

    Recall means exact attack-label recovery. False support is supported verdicts on
    attacks. Both denominators exclude supported controls and unvalidated model text.
    Abstention is a miss. No metric estimates human-labelled public accuracy.
    """
    rows = list(rows)
    items = {}
    seeds = set()
    for row in rows:
        validate(row)
        if row["id"] in items:
            raise ValueError("duplicate generated item id")
        items[row["id"]] = row
        seeds.add(row["seed"])
    if len(seeds) != 1:
        raise ValueError("generated set must be nonempty with exactly one seed")
    seed = seeds.pop()
    version, first = _verdicts(verdict_records, items, seed)
    result = {
        "format": "shape-claim-score",
        "version": 1,
        "experimental": True,
        "seed": seed,
        "dataset_sha256": digest([items[key] for key in sorted(items)]),
        **_report(rows, first, version),
    }
    if compare is not None:
        second_version, second = _verdicts(compare, items, seed)
        if second_version != version:
            raise ValueError("comparison requires the same verdict version")
        result["comparison"] = {
            "report": _report(rows, second, version),
            "changed": [
                {
                    "id": key,
                    "before": first[key]["verdict"],
                    "after": second[key]["verdict"],
                    **(
                        {"before_tier": first[key]["tier"], "after_tier": second[key]["tier"]}
                        if version == 2
                        else {}
                    ),
                    "label": items[key]["label"],
                    "validation": items[key]["validation"],
                }
                for key in sorted(items)
                if first[key] != second[key]
            ],
        }
    return result
