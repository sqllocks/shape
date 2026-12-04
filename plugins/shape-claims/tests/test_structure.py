"""Evidence structure labels are derivable from their synthetic provenance."""

import pyarrow as pa
import pytest
from shape_claims.corruptions import ClaimCorruption, ClaimPlan
from shape_claims.render import dumps, render
from shape_claims.structure import structure

from shape.generation.schema import Relationship

pytestmark = [pytest.mark.conformance, pytest.mark.zero_network]


def fixture():
    tables = {
        "facts": pa.table(
            {
                "id": [1, 2, 3],
                "subject": ["synthetic-a", "synthetic-b", "synthetic-c"],
                "hours": [10, 20, 30],
                "weeks": [2, 4, 6],
                "role_id": [9, 9, 9],
            }
        ),
        "roles": pa.table({"id": [9], "subject": ["synthetic-role"], "level": [3]}),
    }
    plan = ClaimPlan((ClaimCorruption("off_by_one_or_rounding", "facts", "hours", rate=0),))
    return tables, render(tables, plan, seed=42, subject_column="subject")


def test_join_uses_shape_relationship():
    tables, items = fixture()
    relation = Relationship("role", "roles", "facts", ["id"], ["role_id"])
    result = structure(items, tables, relationship=relation, parent_field="level")
    assert result[0]["label"] == "supported"
    assert "its related roles" in result[0]["claim"]
    assert result[0]["evidence"].count(".") == 3
    assert "key [9]" in result[0]["evidence"]
    log = result[0]["structure"]["multi_source"]
    assert log["child_key"] == log["parent_fact"]["key"] == [9]
    assert "level" in result[0]["claim"] and "3" in result[0]["evidence"]
    assert dumps(result) == dumps(
        structure(items, tables, relationship=relation, parent_field="level")
    )


def test_partial_support():
    tables, items = fixture()
    result = structure(items, tables, second_field="weeks", partial_support=True)
    log = result[0]["structure"]["partial_support"]
    assert log["before"] != log["after"]
    assert log["supported_fact"] == items[0]["fact"]
    assert result[0]["label"] == "contradicted"
    assert result[0]["kind"] == "partial_support"


def test_distractor_and_padding():
    tables, items = fixture()
    result = structure(items, tables, distractor=True, padding=1)
    for item in result:
        log = item["structure"]
        assert log["distractor"]["expected_key"] != log["distractor"]["evidence_key"]
        assert item["label"] == "mismatched_evidence"
        assert len(log["padding"]) == 1
        assert log["padding"][0]["passage"] in item["evidence"]
    assert "structure" not in items[0]
    assert dumps(result) == dumps(structure(items, tables, distractor=True, padding=1))
    padded = structure(items, tables, padding=2)
    assert all(item["label"] == "supported" for item in padded)


def test_composite_relationship_and_ambiguous_parent_refusal():
    tables, items = fixture()
    tables["facts"] = tables["facts"].append_column("region", pa.array(["x", "y", "x"]))
    tables["roles"] = pa.table(
        {
            "id": [9, 9],
            "region": ["x", "y"],
            "subject": ["synthetic-role-x", "synthetic-role-y"],
            "level": [3, 7],
        }
    )
    relation = Relationship(
        "role-region", "roles", "facts", ["id", "region"], ["role_id", "region"]
    )
    result = structure(items, tables, relationship=relation, parent_field="level")
    for item in result:
        log = item["structure"]["multi_source"]
        assert log["parent_fact"]["key"] == log["child_key"]
    ambiguous = Relationship("role-only", "roles", "facts", ["id"], ["role_id"])
    with pytest.raises(ValueError, match="exactly one"):
        structure(items, tables, relationship=ambiguous, parent_field="level")


def test_entity_swap_padding_and_distractors_exclude_asserted_subject():
    tables = {
        "facts": pa.table(
            {"id": [1, 2, 3, 4], "subject": ["a", "b", "c", "d"], "hours": [10, 20, 30, 40]}
        )
    }
    plan = ClaimPlan((ClaimCorruption("entity_swap", "facts", "subject"),))
    items = render(
        tables, plan, seed=42, subject_column="subject", entity_fact_columns={"facts": "hours"}
    )
    for item in structure(items, tables, distractor=True, padding=1):
        asserted_key = item["log"]["source_key"]
        log = item["structure"]
        assert log["distractor"]["expected_key"] == asserted_key
        assert log["distractor"]["evidence_key"] != asserted_key
        assert all(passage["key"] != asserted_key for passage in log["padding"])


def test_structure_capability_discovery():
    from shape import engine_capabilities

    (capability,) = engine_capabilities(platform="synthetic-claims", operation="structure_claims")
    assert "shape_claims.structure.structure" in {op.entry_point for op in capability.operations}
