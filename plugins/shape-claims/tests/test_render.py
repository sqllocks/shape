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


@pytest.fixture
def render_seed_42():
    tables = {
        "facts": pa.table(
            {"id": [1, 2], "subject": ["synthetic-a", "synthetic-b"], "hours": [10, 20]}
        )
    }
    plan = ClaimPlan((ClaimCorruption("off_by_one_or_rounding", "facts", "hours", rate=0.5),))
    return lambda: render(tables, plan, seed=42, subject_column="subject")


def test_byte_identity_controls_and_templates(render_seed_42):
    items = render_seed_42()
    assert dumps(items) == dumps(render_seed_42())
    assert {item["label"] for item in items} == {"supported", "contradicted"}
    for item in items:
        validate(item)
        assert item["claim"].count(".") == 1
        assert item["evidence"].count(".") == 2
        assert str(item["fact"]["value"]) in item["evidence"]
        assert item["template_id"] in {"register-v1", "fact-v1"}


def test_render_stamps_attack_and_topic(render_seed_42):
    attack_ids = {
        "contradicted": "checking_claims.off-by-one-or-rounding",
        "supported": "checking_claims.supported-control",
    }
    for item in render_seed_42():
        assert item["attack_id"] == attack_ids[item["label"]]
        assert item["topic_group"] == "invented"
        validate(item)
        if item["label"] == "supported":
            validate(dict(item, expected_tier="single_source"))


def test_unknown_attack_id_rejected(render_seed_42):
    item = dict(render_seed_42()[0], attack_id="checking_claims.unknown")
    with pytest.raises(ValueError, match=r"checking_claims\.unknown"):
        validate(item)


@pytest.mark.parametrize("field", ["attack_id", "topic_group", "expected_tier"])
@pytest.mark.parametrize("value", ["unknown", None, []])
def test_invalid_optional_fields_rejected(render_seed_42, field, value):
    supported = next(item for item in render_seed_42() if item["label"] == "supported")
    with pytest.raises(ValueError, match=field):
        validate(dict(supported, **{field: value}))


def test_old_items_without_tags_still_validate(render_seed_42):
    for item in render_seed_42():
        legacy = {
            key: value
            for key, value in item.items()
            if key not in {"attack_id", "topic_group", "expected_tier"}
        }
        validate(legacy)


def test_ids_unchanged_for_same_seed(render_seed_42):
    assert [item["id"] for item in render_seed_42()] == [
        "cad3df6e8011bcdecd6cad7e71bb2e014ade5940076151ede3ae97e84630580f",
        "f3ed5c0592c48f7f267adffd24719f217a191793830054a29d919f1e6f985120",
    ]


def test_recorded_model_cache_and_validation(tmp_path):
    fixture = json.loads((Path(__file__).parent / "fixtures/paraphrase.json").read_text())
    calls = []

    def create(**request):
        calls.append(request)
        return SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(content=fixture["response"]))]
        )

    client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))
    strategy = CachedModelStrategy(
        model_id=fixture["model_id"], cache=tmp_path, backend="openai-api", client=client
    )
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
        ClaimPlan((ClaimCorruption("off_by_one_or_rounding", "facts", "hours", rate=0),)),
        seed=42,
        subject_column="subject",
        strategy=strategy,
    )
    assert items[0]["validation"] == "unvalidated"
    assert items[0]["model_backend"] == "openai-api"
    items[0]["split"] = "sealed"
    with pytest.raises(ValueError, match="unvalidated"):
        validate(items[0])


def test_generate_command_default_has_no_model(tmp_path):
    import argparse

    from shape_claims.cli import ClaimsCommand

    doc = {
        "format": "shape-claim-input",
        "version": 1,
        "tables": {
            "facts": [
                {"id": 1, "subject": "synthetic-a", "hours": 10},
                {"id": 2, "subject": "synthetic-b", "hours": 20},
            ]
        },
        "subject_column": "subject",
        "corruptions": [{"kind": "off_by_one_or_rounding", "table": "facts", "column": "hours"}],
    }
    source = tmp_path / "input.json"
    source.write_text(json.dumps(doc))
    output = tmp_path / "items.jsonl"
    parser = argparse.ArgumentParser()
    command = ClaimsCommand()
    command.configure(parser)
    args = parser.parse_args(["generate", str(source), "-o", str(output), "--seed", "42"])
    assert command.run(args) == 0
    first = output.read_bytes()
    assert command.run(args) == 0
    assert output.read_bytes() == first
    assert all(json.loads(line)["model_id"] is None for line in first.splitlines())
    doc["topic_group"] = "real_popular"
    source.write_text(json.dumps(doc))
    assert command.run(args) == 0
    tagged = [json.loads(line) for line in output.read_bytes().splitlines()]
    assert all(item["topic_group"] == "real_popular" for item in tagged)
    assert [item["id"] for item in tagged] == [
        json.loads(line)["id"] for line in first.splitlines()
    ]


def test_render_capability_without_loading(monkeypatch):
    from shape import engine_capabilities
    from shape.plugins.host import PluginHost

    monkeypatch.setattr(PluginHost, "get", lambda *args: pytest.fail("loaded plugin"))
    (capability,) = engine_capabilities(platform="synthetic-claims", operation="render_claims")
    assert "shape_claims.render.render" in {op.entry_point for op in capability.operations}


def test_entity_swap_renders_retained_fact_for_wrong_subject():
    tables = {
        "facts": pa.table(
            {"id": [1, 2], "subject": ["synthetic-a", "synthetic-b"], "hours": [10, 20]}
        )
    }
    plan = ClaimPlan((ClaimCorruption("entity_swap", "facts", "subject"),))
    items = render(
        tables, plan, seed=42, subject_column="subject", entity_fact_columns={"facts": "hours"}
    )
    for item in items:
        original_subject = item["fact"]["subject"]
        wrong_subject = item["log"]["after"]
        assert wrong_subject in item["claim"] and original_subject in item["evidence"]
        assert item["fact"]["value"] in item["claim"]
        assert item["label"] == "mismatched_evidence"


def test_malformed_input_reports_usage_error(tmp_path, capsys):
    import argparse

    from shape_claims.cli import ClaimsCommand

    source = tmp_path / "bad.json"
    source.write_text("[]")
    parser = argparse.ArgumentParser()
    command = ClaimsCommand()
    command.configure(parser)
    args = parser.parse_args(["generate", str(source), "-o", str(tmp_path / "out"), "--seed", "42"])
    assert command.run(args) == 2
    assert "expected shape-claim-input version 1" in capsys.readouterr().err


def test_other_kind_does_not_change_a_rendered_claim():
    tables = {
        "facts": pa.table(
            {"id": [1, 2], "subject": ["synthetic-a", "synthetic-b"], "hours": [10, 20]}
        )
    }
    numeric = ClaimCorruption("off_by_one_or_rounding", "facts", "hours")
    entity = ClaimCorruption("entity_swap", "facts", "subject")
    alone = render(tables, ClaimPlan((numeric,)), seed=42, subject_column="subject")
    together = render(
        tables,
        ClaimPlan((numeric, entity)),
        seed=42,
        subject_column="subject",
        entity_fact_columns={"facts": "hours"},
    )
    assert alone == [item for item in together if item["kind"] == numeric.kind]
    for item in together:
        if item["kind"] == "entity_swap":
            assert item["fact"]["value"] in item["claim"]


def test_duplicate_display_names_are_disambiguated_by_key():
    tables = {
        "facts": pa.table(
            {"id": [1, 2], "subject": ["synthetic-role", "synthetic-role"], "hours": [10, 20]}
        )
    }
    items = render(
        tables,
        ClaimPlan((ClaimCorruption("off_by_one_or_rounding", "facts", "hours"),)),
        seed=42,
        subject_column="subject",
    )
    for item in items:
        marker = f"[record {item['fact']['key']}]"
        assert marker in item["claim"] and marker in item["evidence"]


def test_pluggable_identity_strategy_passes_fact_preservation():
    class IdentityStrategy:
        def paraphrase(self, claim, *, seed):
            assert seed == 42
            return claim, "fixture-identity-model"

    tables = {"facts": pa.table({"id": [1], "subject": ["synthetic-a"], "hours": [10]})}
    items = render(
        tables,
        ClaimPlan((ClaimCorruption("off_by_one_or_rounding", "facts", "hours"),)),
        seed=42,
        subject_column="subject",
        strategy=IdentityStrategy(),
    )
    assert items[0]["validation"] == "validated"
    assert items[0]["model_id"] == "fixture-identity-model"
    validate(dict(items[0], split="sealed"))


def test_entity_swap_skips_null_companion():
    tables = {"facts": pa.table({"id": [1, 2], "subject": ["a", "b"], "hours": [None, 20]})}
    plan = ClaimPlan((ClaimCorruption("entity_swap", "facts", "subject"),))
    items = render(
        tables, plan, seed=42, subject_column="subject", entity_fact_columns={"facts": "hours"}
    )
    assert [(item["fact"]["key"], item["validation"]) for item in items] == [(2, "validated")]


def test_codex_cli_default_reads_final_message_and_replays_cache(tmp_path, monkeypatch):
    import subprocess

    fixture = json.loads((Path(__file__).parent / "fixtures/paraphrase.json").read_text())
    calls = []

    def run(args, **kwargs):
        calls.append((args, kwargs))
        if args[1:] == ["login", "status"]:
            return SimpleNamespace(returncode=0, stdout="", stderr="Logged in using ChatGPT")
        assert args[-1] == "-"
        assert "Seed: 42" in kwargs["input"]
        assert "Original synthetic claim." in kwargs["input"]
        assert args[args.index("--model") + 1] == fixture["model_id"]
        Path(args[args.index("--output-last-message") + 1]).write_text(
            fixture["response"] + "\n", encoding="utf-8"
        )
        return SimpleNamespace(returncode=0, stdout="unrelated progress", stderr="")

    monkeypatch.setattr(subprocess, "run", run)
    strategy = CachedModelStrategy(model_id=fixture["model_id"], cache=tmp_path)
    one = strategy.paraphrase("Original synthetic claim.", seed=42)
    two = strategy.paraphrase("Original synthetic claim.", seed=42)
    assert one == two == (fixture["response"], fixture["model_id"])
    assert strategy.backend == "codex-cli"
    assert len(calls) == 2


@pytest.mark.parametrize("mode", ["missing", "signed-out", "api-key"])
def test_codex_cli_requires_subscription_sign_in(tmp_path, monkeypatch, mode):
    import subprocess

    def run(args, **kwargs):
        assert args == ["codex", "login", "status"]
        if mode == "missing":
            raise FileNotFoundError("codex")
        return SimpleNamespace(
            returncode=1 if mode == "signed-out" else 0,
            stdout="",
            stderr="Logged in using an API key" if mode == "api-key" else "Not logged in",
        )

    monkeypatch.setattr(subprocess, "run", run)
    strategy = CachedModelStrategy(model_id="fixture", cache=tmp_path)
    with pytest.raises(ValueError, match="install|sign in with ChatGPT"):
        strategy.paraphrase("Original synthetic claim.", seed=42)
    assert not list(tmp_path.iterdir())
