"""Experimental versioned claim and evidence rendering."""

from __future__ import annotations

import hashlib
import json
from importlib.resources import files
from typing import Any

from shape.chaos.groundtruth import corrupt_tables
from shape_claims.corruptions import ClaimPlan

GENERATOR_VERSION = 1
LABELS = {"supported", "contradicted", "outdated", "unsupported", "mismatched_evidence"}
REQUIRED = {
    "id",
    "claim",
    "evidence",
    "label",
    "changed_field",
    "kind",
    "difficulty",
    "template_id",
    "split",
    "seed",
    "source",
    "generator_version",
}


def digest(value: Any) -> str:
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, ensure_ascii=False, default=str).encode()
    ).hexdigest()


def render(
    tables, plan: ClaimPlan, *, seed: int, subject_column: str, strategy=None
) -> list[dict[str, Any]]:
    """Render changed claims and untouched controls against the original synthetic facts.

    Experimental. Templates are pack v1. Each item's id depends on its key, field and
    seed, never the selected wording. Model items carry an explicit validation status.
    """
    outcome = corrupt_tables(tables, [], seed=seed, claim_corruptor=plan)
    pack = json.loads(files("shape_claims").joinpath("templates/v1.json").read_text())
    changes = {(r["table"], r["row"], r["column"]): r for r in outcome.records}
    items = []
    for spec in plan.corruptions:
        original = tables[spec.table].to_pylist()
        corrupted = outcome.tables[spec.table].to_pylist()
        key_column = plan.keys.get(spec.table, tables[spec.table].column_names[0])
        for row, fact in enumerate(original):
            if fact[spec.column] is None:
                continue
            record = changes.get((spec.table, row, spec.column))
            identity = [GENERATOR_VERSION, seed, spec.table, fact[key_column], spec.column]
            item_id = digest(identity)
            template = pack["templates"][int(item_id[:16], 16) % len(pack["templates"])]
            subject = str(fact[subject_column])
            context = {"subject": subject, "field": spec.column, "value": str(fact[spec.column])}
            evidence = template["evidence"].format(**context)
            context["value"] = str(corrupted[row][spec.column])
            claim = template["claim"].format(**context)
            validation = "validated"
            model_id = None
            if strategy is not None:
                new_claim, model_id = strategy.paraphrase(claim, seed=seed)
                # Deliberately conservative: identity is a deterministic preservation proof.
                validation = "validated" if new_claim == claim else "unvalidated"
                claim = new_claim
            items.append(
                {
                    "format": "shape-claim-item", "version": 1, "id": item_id,
                    "claim": claim,
                    "evidence": evidence,
                    "label": "supported" if record is None else record["label"],
                    "changed_field": spec.column,
                    "kind": "control" if record is None else spec.kind,
                    "difficulty": 0 if record is None else spec.difficulty,
                    "template_id": template["id"],
                    "split": "dev",
                    "seed": seed,
                    "source": "shape-log",
                    "generator_version": GENERATOR_VERSION,
                    "validation": validation,
                    "model_id": model_id,
                    "log": record,
                    "fact": {
                        "table": spec.table,
                        "key": fact[key_column],
                        "subject": subject,
                        "field": spec.column,
                        "value": str(fact[spec.column]),
                    },
                }
            )
    return sorted(items, key=lambda item: item["id"])


def dumps(items) -> str:
    """Experimental canonical UTF-8 JSONL serialization."""
    return "".join(
        json.dumps(item, sort_keys=True, ensure_ascii=False, default=str, allow_nan=False) + "\n"
        for item in items
    )


def validate(item: dict[str, Any]) -> None:
    """Refuse malformed or unsafe experimental item records."""
    if not REQUIRED <= item.keys() or item["label"] not in LABELS:
        raise ValueError("invalid claim item fields or label")
    if item["split"] not in {"dev", "tune", "sealed"}:
        raise ValueError("invalid claim split")
    if item.get("validation") not in {"validated", "unvalidated"}:
        raise ValueError("item needs validated or unvalidated status")
    if item["split"] == "sealed" and item["validation"] == "unvalidated":
        raise ValueError("unvalidated items cannot enter sealed data")
    if not isinstance(item["difficulty"], (int, float)) or item["difficulty"] < 0:
        raise ValueError("invalid difficulty")
