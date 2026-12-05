"""Difficulty changes magnitude, preserving row selection and score grouping."""

import pyarrow as pa
import pytest
from shape_claims.corruptions import ClaimCorruption, ClaimPlan
from shape_claims.difficulty import with_difficulty
from shape_claims.render import render
from shape_claims.score import score

pytestmark = [pytest.mark.conformance, pytest.mark.zero_network]


def test_three_percent_and_three_hundred_percent():
    tables = {"facts": pa.table({"id": [1], "subject": ["synthetic-a"], "hours": [100.0]})}
    plan = ClaimPlan((ClaimCorruption("unit_or_magnitude", "facts", "hours", difficulty=2),))
    for magnitude, expected in [(1.03, 103), (4, 400)]:
        items = render(tables, with_difficulty(plan, magnitude), seed=42, subject_column="subject")
        assert items[0]["log"]["after"] == expected
        assert items[0]["log"]["difficulty"] == items[0]["difficulty"] == magnitude
        result = score(items, [{"id": items[0]["id"], "seed": 42, "verdict": "contradicted"}])
        assert result["groups"]["difficulty"][str(magnitude)]["recall"] == 1
    assert plan.corruptions[0].difficulty == 2


def test_invalid_difficulty_and_structural_discovery():
    from shape import engine_capabilities

    assert engine_capabilities(platform="synthetic-claims", operation="claim_difficulty")
    plan = ClaimPlan((ClaimCorruption("negation", "facts", "active"),))
    with pytest.raises(ValueError, match="requires"):
        with_difficulty(plan, 3)
    with pytest.raises(ValueError, match="finite"):
        with_difficulty(plan, float("nan"))
