"""Stable group partitioning and explicit sealed canary listing."""

import argparse
import json

import pyarrow as pa
import pytest
from shape_claims.cli import ClaimsCommand
from shape_claims.corruptions import ClaimCorruption, ClaimPlan
from shape_claims.render import dumps, render
from shape_claims.splits import canaries, partition

pytestmark = [pytest.mark.conformance, pytest.mark.zero_network]


def generated(keys):
    table = pa.table({"id": keys, "subject": [f"synthetic-{key}" for key in keys], "hours": keys})
    return render(
        {"facts": table},
        ClaimPlan((ClaimCorruption("off_by_one_or_rounding", "facts", "hours", rate=0),)),
        seed=42,
        subject_column="subject",
    )


def test_stable_when_reordered_or_extended():
    original = partition(generated(list(range(1, 101))))
    reordered = partition(generated(list(range(100, 0, -1))))
    extended = partition(generated(list(range(1, 121))))
    assert dumps(original) == dumps(reordered)
    assert {i["id"]: i["split"] for i in original}.items() <= {
        i["id"]: i["split"] for i in extended
    }.items()
    assert {i["split"] for i in original} == {"dev", "tune", "sealed"}
    assert dumps(partition(original)) == dumps(original)


def test_unvalidated_exclusion_and_canary_command(tmp_path, capsys):
    items = generated([1, 2])
    items[0]["validation"] = "unvalidated"
    split = partition(items, dev=0, tune=0)
    assert split[0]["split"] == "dev"
    assert len(canaries(split)) == 1
    source = tmp_path / "items.jsonl"
    source.write_text(dumps(split))
    parser = argparse.ArgumentParser()
    command = ClaimsCommand()
    command.configure(parser)
    assert command.run(parser.parse_args(["canaries", str(source)])) == 0
    assert json.loads(capsys.readouterr().out)["canaries"] == canaries(split)


def test_discovery():
    from shape import engine_capabilities

    assert engine_capabilities(platform="synthetic-claims", operation="partition_claims")


def test_missing_canary_fails_closed():
    items = partition(generated([1]), dev=0, tune=0)
    items[0].pop("canary")
    with pytest.raises(ValueError, match="missing"):
        canaries(items)


def test_mixed_validation_moves_the_entire_sealed_group_to_dev():
    with_canaries = partition(generated([1, 2]), dev=0, tune=0)
    valid, sealed = with_canaries
    mixed = dict(valid, id="mixed-variant", validation="unvalidated")
    mixed.pop("canary")
    mixed["evidence"] = mixed["evidence"].removesuffix(" " + valid["canary"])
    sealed_variant = dict(sealed, id="sealed-variant")
    sealed_variant.pop("canary")
    sealed_variant["evidence"] = sealed_variant["evidence"].removesuffix(" " + sealed["canary"])

    result = partition([valid, mixed, sealed, sealed_variant], dev=0, tune=0)
    replay = partition(list(reversed(result)), dev=0, tune=0)
    assert dumps(result) == dumps(replay)
    groups = {}
    for item in result:
        groups.setdefault(item["fact"]["key"], set()).add(item["split"])
    assert groups == {valid["fact"]["key"]: {"dev"}, sealed["fact"]["key"]: {"sealed"}}
    assert canaries(result) == [sealed["canary"]]
    for item in result:
        if item["split"] != "sealed":
            assert "canary" not in item
            assert "SHAPE_CLAIM_CANARY_" not in item["evidence"]
