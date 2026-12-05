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


def run_holdout(tmp_path, items):
    source = tmp_path / "items.jsonl"
    source.write_text(dumps(items), encoding="utf-8")
    parser = argparse.ArgumentParser()
    command = ClaimsCommand()
    command.configure(parser)
    return command.run(parser.parse_args(["check-holdout", str(source)]))


def test_check_holdout_lists_canaries_for_clean_splits(tmp_path, capsys):
    sealed = partition(generated([1]), dev=0, tune=0)[0]
    clean = generated([2, 3])
    clean[1]["split"] = "tune"
    assert run_holdout(tmp_path, [sealed, *clean]) == 0
    assert json.loads(capsys.readouterr().out) == {
        "experimental": True,
        "canaries": [sealed["canary"]],
        "leaks": [],
    }


def test_check_holdout_reports_text_crossing_field_boundaries(tmp_path, capsys):
    sealed = partition(generated([1]), dev=0, tune=0)[0]
    dev, tune = generated([2, 3])
    tune["split"] = "tune"
    dev["claim"] = "Copied marker: " + sealed["canary"]
    dev["evidence"] = "Quoted claim: " + sealed["claim"]
    evidence = sealed["evidence"].removesuffix(" " + sealed["canary"])
    tune["paraphrase"] = "Quoted passage: " + evidence.replace(" ", "  ")
    assert run_holdout(tmp_path, [sealed, dev, tune]) == 1
    report = json.loads(capsys.readouterr().out)
    assert report["canaries"] == [sealed["canary"]]
    assert {
        (leak["kind"], leak["item_id"], leak["split"], leak["field"], leak["text"])
        for leak in report["leaks"]
    } == {
        ("canary", dev["id"], "dev", "claim", sealed["canary"]),
        ("text", dev["id"], "dev", "evidence", sealed["claim"]),
        ("text", tune["id"], "tune", "paraphrase", evidence),
    }
    assert all(leak["sealed_item_ids"] == [sealed["id"]] for leak in report["leaks"])


def test_check_holdout_detects_same_group_with_rewritten_text(tmp_path, capsys):
    sealed = partition(generated([1]), dev=0, tune=0)[0]
    dev = generated([1])[0]
    dev.update(id="rewritten", claim="A new assertion.", evidence="A new passage.")
    assert run_holdout(tmp_path, [sealed, dev]) == 1
    report = json.loads(capsys.readouterr().out)
    assert report["leaks"] == [
        {
            "kind": "key_group",
            "item_id": "rewritten",
            "split": "dev",
            "field": "fact",
            "key": ["facts", 1],
            "sealed_item_ids": [sealed["id"]],
        }
    ]


def test_check_holdout_discovery():
    from shape import engine_capabilities

    (capability,) = engine_capabilities(
        platform="synthetic-claims", operation="check_claim_holdout"
    )
    assert any(
        op.name == "check_claim_holdout" and op.entry_point == "shape_claims.splits.check_holdout"
        for op in capability.operations
    )
