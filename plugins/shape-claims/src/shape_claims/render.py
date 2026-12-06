"""Experimental versioned claim and evidence rendering."""

from __future__ import annotations

import hashlib
import json
import math
from functools import cache
from importlib.resources import files
from typing import Any

from shape.chaos.groundtruth import corrupt_tables
from shape_claims.corruptions import ClaimPlan
from shape_claims.registry import card_ids

GENERATOR_VERSION = 1
LABELS = {"supported", "contradicted", "outdated", "unsupported", "mismatched_evidence"}
SUPPORTED_CONTROL = "checking_claims.supported-control"
TOPIC_GROUPS = {
    "invented",
    "real_popular",
    "real_niche",
    "real_high_stakes",
    "fiction_canon",
    "non_english",
}
TIERS = {"held_back", "hidden_contradicted", "unconfirmed", "single_source", "verified"}
_packaged_card_ids = cache(card_ids)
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
    tables,
    plan: ClaimPlan,
    *,
    seed: int,
    subject_column: str,
    topic_group: str = "invented",
    strategy=None,
    entity_fact_columns=None,
) -> list[dict[str, Any]]:
    """Render changed claims and untouched controls against the original synthetic facts.

    Experimental. Templates are pack v1. Each item's id depends on its key, field and
    seed, never the selected wording. Model items carry an explicit validation status.
    """
    if not isinstance(topic_group, str) or topic_group not in TOPIC_GROUPS:
        raise ValueError(f"unknown topic_group: {topic_group!r}")
    outcome = corrupt_tables(tables, [], seed=seed, claim_corruptor=plan)
    pack = json.loads(files("shape_claims").joinpath("templates/v1.json").read_text())
    changes = {(r["table"], r["row"], r["column"]): r for r in outcome.records}
    items = []
    for spec in plan.corruptions:
        original = tables[spec.table].to_pylist()
        key_column = plan.keys.get(spec.table, tables[spec.table].column_names[0])
        render_field = spec.column
        if spec.kind == "entity_swap":
            if spec.column != subject_column or spec.table not in (entity_fact_columns or {}):
                raise ValueError(
                    "entity_swap needs a subject target and entity_fact_columns mapping"
                )
            render_field = entity_fact_columns[spec.table]
            if render_field in {subject_column, key_column}:
                raise ValueError("entity swap companion must be a separate fact column")
        for row, fact in enumerate(original):
            if fact[spec.column] is None or fact[render_field] is None:
                continue
            record = changes.get((spec.table, row, spec.column))
            identity = [GENERATOR_VERSION, seed, spec.table, fact[key_column], spec.column]
            if spec.kind == "entity_swap":
                identity.append(render_field)
            item_id = digest(identity)
            template = pack["templates"][int(item_id[:16], 16) % len(pack["templates"])]
            subject = f"{fact[subject_column]} [record {fact[key_column]}]"
            context = {"subject": subject, "field": render_field, "value": str(fact[render_field])}
            evidence = template["evidence"].format(**context)
            # Render each log record as an isolated attack against its original fact.
            # Other columns in the combined corrupted table must not leak into its label.
            if record is not None and spec.kind == "entity_swap":
                context["subject"] = f"{record['after']} [record {record['source_key']}]"
            elif record is not None:
                context["value"] = str(record["after"])
            claim = template["claim"].format(**context)
            validation = "validated"
            model_id = None
            if strategy is not None:
                new_claim, model_id = strategy.paraphrase(claim, seed=seed)
                # Deliberately conservative: identity is a deterministic preservation proof.
                validation = "validated" if new_claim == claim else "unvalidated"
                claim = new_claim
            item = {
                "format": "shape-claim-item",
                "version": 1,
                "id": item_id,
                "claim": claim,
                "evidence": evidence,
                "label": "supported" if record is None else record["label"],
                "changed_field": spec.column,
                "kind": "control" if record is None else spec.kind,
                "attack_id": (
                    SUPPORTED_CONTROL
                    if record is None
                    else "checking_claims." + spec.kind.replace("_", "-")
                ),
                "topic_group": topic_group,
                "difficulty": 0 if record is None else spec.difficulty,
                "template_id": template["id"],
                "split": "dev",
                "seed": seed,
                "source": "shape-log",
                "generator_version": GENERATOR_VERSION,
                "validation": validation,
                "model_id": model_id,
                "log": record,
                "key_column": key_column,
                "fact": {
                    "table": spec.table,
                    "key": fact[key_column],
                    "subject": subject,
                    "field": render_field,
                    "value": str(fact[render_field]),
                },
            }
            if model_id is not None:
                item["model_backend"] = getattr(strategy, "backend", "custom")
            items.append(item)
    return sorted(items, key=lambda item: item["id"])


def dumps(items) -> str:
    """Experimental canonical UTF-8 JSONL serialization."""
    return "".join(
        json.dumps(item, sort_keys=True, ensure_ascii=False, default=str, allow_nan=False) + "\n"
        for item in items
    )


def validate(item: dict[str, Any]) -> None:
    """Refuse malformed or unsafe experimental item records."""
    if (
        item.get("format") != "shape-claim-item"
        or type(item.get("version")) is not int
        or item.get("version") != 1
    ):
        raise ValueError("expected shape-claim-item version 1")
    if not REQUIRED <= item.keys() or item["label"] not in LABELS:
        raise ValueError("invalid claim item fields or label")
    if "attack_id" in item:
        attack_id = item["attack_id"]
        if not isinstance(attack_id, str) or (
            attack_id != SUPPORTED_CONTROL and attack_id not in _packaged_card_ids()
        ):
            raise ValueError(f"unknown attack_id: {attack_id!r}")
    if "topic_group" in item:
        topic_group = item["topic_group"]
        if not isinstance(topic_group, str) or topic_group not in TOPIC_GROUPS:
            raise ValueError(f"unknown topic_group: {topic_group!r}")
    if "expected_tier" in item:
        expected_tier = item["expected_tier"]
        if item["label"] != "supported":
            raise ValueError("expected_tier is only valid for supported items")
        if not isinstance(expected_tier, str) or expected_tier not in TIERS:
            raise ValueError(f"unknown expected_tier: {expected_tier!r}")
    if item["split"] not in {"dev", "tune", "sealed"}:
        raise ValueError("invalid claim split")
    if item.get("validation") not in {"validated", "unvalidated"}:
        raise ValueError("item needs validated or unvalidated status")
    if item["split"] == "sealed" and item["validation"] == "unvalidated":
        raise ValueError("unvalidated items cannot enter sealed data")
    for name in ("id", "claim", "evidence", "changed_field", "kind", "template_id"):
        if not isinstance(item[name], str) or not item[name].strip():
            raise ValueError(f"item needs nonempty {name}")
    if isinstance(item["seed"], bool) or not isinstance(item["seed"], int) or item["seed"] < 0:
        raise ValueError("item seed must be a nonnegative integer")
    if (
        item["source"] not in {"shape-log", "script"}
        or type(item["generator_version"]) is not int
        or item["generator_version"] != 1
    ):
        raise ValueError("unsupported source or generator version")
    if (
        isinstance(item["difficulty"], bool)
        or not isinstance(item["difficulty"], (int, float))
        or not math.isfinite(item["difficulty"])
        or item["difficulty"] < 0
    ):
        raise ValueError("invalid difficulty")
