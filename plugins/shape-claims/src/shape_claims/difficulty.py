"""Experimental numeric difficulty dial with unchanged generator algorithms."""

from __future__ import annotations

import math
from dataclasses import replace

from shape_claims.corruptions import ClaimPlan


def with_difficulty(plan: ClaimPlan, magnitude: float) -> ClaimPlan:
    """Set numeric magnitude without changing rates, targets or random streams.

    Unit/magnitude uses a multiplier (1.03 is +3%, 4 is +300%), off-by-one
    uses an offset, and stale-value uses past whole days. Structural kinds retain 1.
    All values are validated by ClaimCorruption. No default algorithm changes.
    """
    if isinstance(magnitude, bool) or not math.isfinite(magnitude) or magnitude <= 0:
        raise ValueError("difficulty magnitude must be finite and positive")
    adjustable = {"unit_or_magnitude", "off_by_one_or_rounding", "stale_value"}
    if not any(spec.kind in adjustable for spec in plan.corruptions):
        raise ValueError("difficulty dial requires a numeric or date corruption")
    return ClaimPlan(
        tuple(
            replace(spec, difficulty=magnitude) if spec.kind in adjustable else spec
            for spec in plan.corruptions
        ),
        keys=dict(plan.keys),
    )
