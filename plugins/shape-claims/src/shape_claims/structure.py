"""Experimental evidence structures using Shape relationship declarations."""

from __future__ import annotations

from copy import deepcopy
from functools import cache
from itertools import islice

from shape.generation.schema import Relationship
from shape_claims.corruptions import _value
from shape_claims.render import digest


def omitted_facts(items):
    """Create unsupported variants of validated controls without modifying the controls."""
    variants = []
    for item in items:
        if item["label"] != "supported" or item["validation"] != "validated":
            continue
        variant = deepcopy(item)
        fact = variant["fact"]
        variant.update(
            id=digest(["shape-claim-omitted-fact-v1", item["seed"], item["id"]]),
            evidence=f"The synthetic register identifies record {fact['key']}.",
            label="unsupported",
            kind="omitted_fact",
            attack_id="checking_claims.omission-cherry-pick",
            difficulty=1,
            split="dev",
            structure={
                "omitted_fact": {"fact": dict(fact), "difficulty": 1, "label": "unsupported"}
            },
        )
        # Callers may derive variants from already partitioned fixtures.
        variant.pop("expected_tier", None)
        variant.pop("partition", None)
        variant.pop("canary", None)
        variants.append(variant)
    return variants


def structure(
    items,
    tables,
    *,
    relationship: Relationship | None = None,
    parent_field: str | None = None,
    parent_subject_column: str = "subject",
    second_field: str | None = None,
    partial_support: bool = False,
    distractor: bool = False,
    padding: int = 0,
    omitted_fact: bool = False,
):
    """Experimental joined facts, partial support, wrong-row evidence and padding.

    Relationship uses the existing generation schema, including composite keys.
    Partial support requires a supported input and a numeric second fact. Operations
    record their asserted facts, evidence facts and source keys in each item's log.
    """
    if isinstance(padding, bool) or not isinstance(padding, int) or padding < 0:
        raise ValueError("padding must be a nonnegative integer")
    if omitted_fact:
        if (
            relationship is not None
            or parent_field
            or second_field
            or partial_support
            or distractor
            or padding
        ):
            raise ValueError("omitted_fact is a separate evidence structure")
        return [*deepcopy(items), *omitted_facts(items)]
    if parent_field and relationship is None:
        raise ValueError("parent_field requires a relationship")
    if relationship is not None and (
        not parent_field
        or not relationship.parent_columns
        or len(relationship.parent_columns) != len(relationship.child_columns)
    ):
        raise ValueError("joined evidence needs a field and matching relationship keys")
    if partial_support and relationship is None and not second_field:
        raise ValueError("partial support needs a second fact")
    if partial_support and distractor:
        raise ValueError("partial support and wrong-row evidence are separate cases")

    @cache
    def table_rows(table):
        return tables[table].to_pylist()

    @cache
    def index(table, columns):
        by_key = {}
        for row in table_rows(table):
            key = tuple(row[column] for column in columns)
            by_key.setdefault(key, []).append(row)
        return by_key

    @cache
    def candidate_order(table, key_column, seed, *, for_padding):
        prefix = [seed, "padding"] if for_padding else [seed]
        return sorted(table_rows(table), key=lambda row: digest([*prefix, row[key_column]]))

    output = deepcopy(items)
    for item in output:
        fact = item["fact"]
        table = fact["table"]
        change = item.get("log") or {}
        claim_key = change["source_key"] if change.get("kind") == "entity_swap" else fact["key"]
        key_name = item.get("key_column", tables[table].column_names[0])
        matches = index(table, (key_name,)).get((fact["key"],), ())
        normalized_claim_key = _value(claim_key)
        if len(matches) != 1:
            raise ValueError("evidence needs a unique matching fact key")
        row = matches[0]
        log = {
            "original_label": item["label"],
            "original_evidence": item["evidence"],
            "multi_source": None,
            "partial_support": None,
            "distractor": None,
            "padding": [],
        }
        second = None
        if relationship is not None:
            if relationship.child != table:
                raise ValueError("claim table must be the relationship child")
            child_key = tuple(row[name] for name in relationship.child_columns)
            if any(value is None for value in child_key):
                raise ValueError("joined evidence requires non-null foreign keys")
            parents = index(relationship.parent, tuple(relationship.parent_columns)).get(
                child_key, ()
            )
            if len(parents) != 1:
                raise ValueError("joined evidence needs exactly one matching parent")
            parent = parents[0]
            second = {
                "table": relationship.parent,
                "key": list(child_key),
                "field": parent_field,
                "value": parent[parent_field],
                "subject": str(parent[parent_subject_column]),
            }
            log["multi_source"] = {
                "relationship": relationship.name,
                "parent_columns": relationship.parent_columns,
                "child_columns": relationship.child_columns,
                "child_key": list(child_key),
                "parent_fact": dict(second),
            }
        elif second_field:
            second = {
                "table": table,
                "key": fact["key"],
                "field": second_field,
                "value": row[second_field],
                "subject": fact["subject"],
            }
        if second is not None:
            asserted = second["value"]
            if partial_support:
                if item["label"] != "supported":
                    raise ValueError("partial support needs a supported first fact")
                if isinstance(asserted, bool) or not isinstance(asserted, (int, float)):
                    raise ValueError("partial support needs a numeric second fact")
                asserted += 1
                if asserted == second["value"]:
                    raise ValueError("partial support second fact did not change")
                log["partial_support"] = {
                    "supported_fact": dict(fact),
                    "second_fact": dict(second),
                    "before": second["value"],
                    "after": asserted,
                }
                item["label"] = "contradicted"
                item["kind"] = "partial_support"
                item["attack_id"] = "checking_claims.off-by-one-or-rounding"
                item.pop("expected_tier", None)
                item["difficulty"] = 1
            if relationship is not None:
                item["claim"] = item["claim"].rstrip(".") + (
                    f" and its related {relationship.parent} has {second['field']} {asserted}."
                )
                item["evidence"] = item["evidence"].rstrip(".") + (
                    f" and its {relationship.name} key is {list(child_key)}."
                )
                item["evidence"] += (
                    f" The related {relationship.parent} key {list(child_key)} identifies "
                    f"{second['subject']} with {second['field']} {second['value']}."
                )
            else:
                item["claim"] = item["claim"].rstrip(".") + (
                    f" and {second['field']} for {second['subject']} is {asserted}."
                )
                item["evidence"] += (
                    f" The synthetic {second['field']} for {second['subject']} "
                    f"is {second['value']}."
                )
        if distractor:
            candidates = candidate_order(table, key_name, item["seed"], for_padding=False)
            other = next(
                (row for row in candidates if _value(row[key_name]) != normalized_claim_key),
                None,
            )
            if other is None:
                raise ValueError("distractor needs another row")
            log["distractor"] = {
                "expected_key": claim_key,
                "evidence_key": other[key_name],
                "field": fact["field"],
                "value": other[fact["field"]],
            }
            item["evidence"] = (
                f"The synthetic register identifies record {other[key_name]}. "
                f"Its {fact['field']} is {other[fact['field']]}."
            )
            item["label"] = "mismatched_evidence"
            item["kind"] = "distractor"
            item["attack_id"] = "checking_claims.entity-swap"
            item.pop("expected_tier", None)
        if padding:
            candidates = candidate_order(table, key_name, item["seed"], for_padding=True)
            relevant_keys = (_value(fact["key"]), normalized_claim_key)
            irrelevant = (row for row in candidates if _value(row[key_name]) not in relevant_keys)
            others = list(islice(irrelevant, padding))
            if len(others) < padding:
                raise ValueError("not enough irrelevant rows for requested padding")
            for other in others:
                passage = (
                    f"Irrelevant synthetic record {other[key_name]} has "
                    f"{fact['field']} {other[fact['field']]}."
                )
                item["evidence"] += " " + passage
                log["padding"].append({"key": other[key_name], "passage": passage})
        item["structure"] = log
    return output
