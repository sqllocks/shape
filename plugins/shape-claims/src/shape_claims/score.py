"""Experimental scoring of construction labels. No network or model dependencies."""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any

from shape_claims.render import LABELS, digest, validate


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
    z = 1.959963984540054
    p = successes / count
    denominator = 1 + z * z / count
    center = (p + z * z / (2 * count)) / denominator
    half = z * math.sqrt(p * (1 - p) / count + z * z / (4 * count * count)) / denominator
    lower = 0.0 if successes == 0 else max(0.0, min(1.0, center - half))
    upper = 1.0 if successes == count else max(0.0, min(1.0, center + half))
    return [lower, upper]


def _verdicts(records, items, seed):
    result = {}
    for record in records:
        if set(record) != {"id", "seed", "verdict"}:
            raise ValueError("verdict fields must be id, seed and verdict")
        if type(record["seed"]) is not int or record["seed"] != seed:
            raise ValueError("verdict seed does not match generated set")
        if record["verdict"] not in LABELS | {"abstain"}:
            raise ValueError("unknown verdict")
        key = record["id"]
        if key in result:
            raise ValueError("duplicate verdict id")
        result[key] = record["verdict"]
    if set(result) != set(items):
        raise ValueError("verdict ids must exactly match the generated set")
    return result


def _metrics(rows, verdicts):
    attacks = [row for row in rows if row["label"] != "supported"]
    count = len(attacks)
    correct = sum(verdicts[row["id"]] == row["label"] for row in attacks)
    false_support = sum(verdicts[row["id"]] == "supported" for row in attacks)
    return {
        "count": len(rows),
        "attacks": count,
        "correct": correct,
        "misses": count - correct,
        "false_support_count": false_support,
        "recall": correct / count if count else None,
        "false_support_rate": false_support / count if count else None,
        "recall_wilson_95": wilson(correct, count),
        "false_support_wilson_95": wilson(false_support, count),
        "zero_miss_rule_of_three_95": min(1.0, 3 / count) if count and correct == count else None,
        "supported_controls": len(rows) - count,
        "correct_controls": sum(
            row["label"] == verdicts[row["id"]] for row in rows if row["label"] == "supported"
        ),
    }


def _report(rows, verdicts):
    validated = [row for row in rows if row["validation"] == "validated"]
    unvalidated = [row for row in rows if row["validation"] == "unvalidated"]
    groups = {}
    for dimension in ("kind", "difficulty", "template_id"):
        buckets = {}
        for row in validated:
            value = row[dimension]
            key = (
                str(int(value)) if dimension == "difficulty" and value == int(value) else str(value)
            )
            buckets.setdefault(key, []).append(row)
        groups[dimension] = {
            key: _metrics(bucket, verdicts) for key, bucket in sorted(buckets.items())
        }
    return {
        "overall": _metrics(validated, verdicts),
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
    first = _verdicts(verdict_records, items, seed)
    result = {
        "format": "shape-claim-score",
        "version": 1,
        "experimental": True,
        "seed": seed,
        "dataset_sha256": digest([items[key] for key in sorted(items)]),
        **_report(rows, first),
    }
    if compare is not None:
        second = _verdicts(compare, items, seed)
        result["comparison"] = {
            "report": _report(rows, second),
            "changed": [
                {
                    "id": key,
                    "before": first[key],
                    "after": second[key],
                    "label": items[key]["label"],
                    "validation": items[key]["validation"],
                }
                for key in sorted(items)
                if first[key] != second[key]
            ],
        }
    return result
