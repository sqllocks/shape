"""Experimental immutable-key split assignment and sealed canary markers."""

from __future__ import annotations

from copy import deepcopy

from shape_claims.render import digest, validate


def partition(items, *, dev: int = 60, tune: int = 20):
    """Experimental hash split; defaults to 60/20/20, independent of seed and row order.

    Percentages are integer bucket thresholds fixed for a benchmark. Changing them
    deliberately changes assignment. Same table/key variants stay together. The
    sealed canary is a deterministic marker, not a guarantee against leakage.
    """
    if any(isinstance(v, bool) or not isinstance(v, int) or v < 0 for v in (dev, tune)):
        raise ValueError("split thresholds must be nonnegative integer percentages")
    if dev + tune > 100:
        raise ValueError("dev plus tune cannot exceed 100")
    result = deepcopy(items)
    unvalidated_groups = {
        digest(["shape-claim-split-v1", item["fact"]["table"], item["fact"]["key"]])
        for item in result
        if item["validation"] == "unvalidated"
    }
    for item in result:
        fact = item["fact"]
        group = ["shape-claim-split-v1", fact["table"], fact["key"]]
        group_hash = digest(group)
        bucket = int(group_hash, 16) % 100
        split = "dev" if bucket < dev else "tune" if bucket < dev + tune else "sealed"
        if split == "sealed" and group_hash in unvalidated_groups:
            split = "dev"
        item["split"] = split
        item["partition"] = {
            "version": 1,
            "key": group[1:],
            "bucket": bucket,
            "dev": dev,
            "tune": tune,
            "unvalidated_excluded": group_hash in unvalidated_groups and bucket >= dev + tune,
        }
        # Repartitioning is idempotent, including marker insertion.
        old = item.pop("canary", None)
        if old:
            item["evidence"] = item["evidence"].removesuffix(" " + old)
        if split == "sealed":
            marker = "SHAPE_CLAIM_CANARY_" + group_hash[:24]
            item["canary"] = marker
            item["evidence"] += " " + marker
        validate(item)
    return sorted(result, key=lambda item: item["id"])


def canaries(items) -> list[str]:
    """List unique planted sealed markers, refusing misplaced or missing markers."""
    markers = set()
    for item in items:
        validate(item)
        marker = item.get("canary")
        if item["split"] == "sealed" and not marker:
            raise ValueError("sealed evidence is missing its canary")
        if marker:
            if item["split"] != "sealed" or marker not in item["evidence"]:
                raise ValueError("canary must occur in sealed evidence")
            markers.add(marker)
    return sorted(markers)


def _holdout_group(item):
    fact = item.get("fact")
    if (
        not isinstance(fact, dict)
        or not isinstance(fact.get("table"), str)
        or not fact["table"]
        or fact.get("key") is None
    ):
        raise ValueError(f"item {item['id']!r} needs a fact table and key for holdout checking")
    return [fact["table"], fact["key"]]


def _holdout_text(item):
    for field in ("claim", "evidence", "paraphrase", "paraphrase_text"):
        value = item.get(field)
        if value is not None:
            if not isinstance(value, str):
                raise ValueError(f"item {item['id']!r} {field} must be text")
            if field == "evidence" and item["split"] == "sealed" and item.get("canary"):
                value = value.removesuffix(" " + item["canary"])
            if normalized := " ".join(value.split()):
                yield field, normalized


def check_holdout(items):
    """List sealed markers and report copied text, canaries, and split key groups."""
    items = sorted(items, key=lambda item: item["id"])
    for item in items:
        validate(item)
    sealed = [item for item in items if item["split"] == "sealed"]
    markers = canaries(sealed)
    sealed_groups = {}
    marker_sources = {}
    text_sources = {}
    for item in sealed:
        sealed_groups.setdefault(digest(_holdout_group(item)), set()).add(item["id"])
        marker_sources.setdefault(item["canary"], set()).add(item["id"])
        for _, value in _holdout_text(item):
            text_sources.setdefault(value, set()).add(item["id"])

    leaks = []
    for item in items:
        if item["split"] == "sealed":
            continue
        location = {"item_id": item["id"], "split": item["split"]}
        key = _holdout_group(item)
        if sources := sealed_groups.get(digest(key)):
            leaks.append(
                {
                    **location,
                    "kind": "key_group",
                    "field": "fact",
                    "key": key,
                    "sealed_item_ids": sorted(sources),
                }
            )
        for field, text in _holdout_text(item):
            for kind, index in (("canary", marker_sources), ("text", text_sources)):
                for value, sources in index.items():
                    if value in text:
                        leaks.append(
                            {
                                **location,
                                "kind": kind,
                                "field": field,
                                "text": value,
                                "sealed_item_ids": sorted(sources),
                            }
                        )
    return {"experimental": True, "canaries": markers, "leaks": leaks}
