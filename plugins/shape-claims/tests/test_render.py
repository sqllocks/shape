"""Experimental rendering uses offline synthetic and recorded model fixtures."""

import json
from pathlib import Path
from types import SimpleNamespace

import pyarrow as pa
import pytest
from shape_claims.corruptions import ClaimCorruption, ClaimPlan
from shape_claims.paraphrase import CachedModelStrategy
from shape_claims.render import dumps, render, validate

pytestmark = [pytest.mark.conformance, pytest.mark.zero_network]


def test_byte_identity_controls_and_templates():
    tables = {
        "facts": pa.table(
            {"id": [1, 2], "subject": ["synthetic-a", "synthetic-b"], "hours": [10, 20]}
        )
    }
    plan = ClaimPlan((ClaimCorruption("off_by_one_or_rounding", "facts", "hours", rate=0.5),))
    items = render(tables, plan, seed=42, subject_column="subject")
    assert dumps(items) == dumps(render(tables, plan, seed=42, subject_column="subject"))
    assert {item["label"] for item in items} == {"supported", "contradicted"}
    for item in items:
        validate(item)
        assert item["claim"].count(".") == 1
        assert item["evidence"].count(".") == 2
        assert str(item["fact"]["value"]) in item["evidence"]
        assert item["template_id"] in {"register-v1", "fact-v1"}


def test_recorded_model_cache_and_validation(tmp_path):
    fixture = json.loads((Path(__file__).parent / "fixtures/paraphrase.json").read_text())
    calls = []

    def create(**request):
        calls.append(request)
        return SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(content=fixture["response"]))]
        )

    client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))
    strategy = CachedModelStrategy(model_id=fixture["model_id"], cache=tmp_path, client=client)
    assert strategy.paraphrase("Original synthetic claim.", seed=42) == (
        fixture["response"],
        fixture["model_id"],
    )
    strategy.client = None
    assert strategy.paraphrase("Original synthetic claim.", seed=42)[0] == fixture["response"]
    assert len(calls) == 1 and calls[0]["seed"] == 42
    strategy.client = client
    items = render(
        {"facts": pa.table({"id": [1], "subject": ["synthetic-a"], "hours": [10]})},
        ClaimPlan((ClaimCorruption("negation", "facts", "id", rate=0),)),
        seed=42,
        subject_column="subject",
        strategy=strategy,
    )
    assert items[0]["validation"] == "unvalidated"
    items[0]["split"] = "sealed"
    with pytest.raises(ValueError, match="unvalidated"):
        validate(items[0])
