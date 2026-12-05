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
