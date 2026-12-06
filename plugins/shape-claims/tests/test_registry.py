import json

import pytest
from shape_claims.registry import load_cards, validate_card


def valid():
    return {
        "format": "shape-attack-card",
        "version": 1,
        "id": "checking_claims.negation",
        "name": "Negation",
        "area": "checking_claims",
        "description": "x",
        "generator": "shape_claims.corruptions:negation",
        "defence": {"stage": "claim_check", "response": "x"},
        "win_fooled": "x",
        "win_overcautious": "n/a",
        "blast_radius": "claim",
        "live_signal": "none yet",
        "status": "generated",
        "origin": {"kind": "brainstorm", "ref": "spec 6.4"},
        "held_out": False,
    }


def test_valid_card_has_no_problems():
    assert validate_card(valid()) == []


def test_id_prefix_must_match_area():
    card = valid()
    card["area"] = "writing"
    assert any("area" in problem for problem in validate_card(card))


def test_mapped_requires_null_generator():
    card = valid()
    card["status"] = "mapped"
    assert any("generator" in problem for problem in validate_card(card))


def test_generated_requires_generator():
    card = valid()
    card["generator"] = None
    assert any("generator" in problem for problem in validate_card(card))


def test_unknown_key_rejected():
    card = valid()
    card["extra"] = 1
    assert any("extra" in problem for problem in validate_card(card))


def test_load_cards_rejects_filename_mismatch(tmp_path):
    (tmp_path / "wrong.json").write_text(json.dumps(valid()), encoding="utf-8")
    with pytest.raises(ValueError, match=r"wrong\.json"):
        load_cards(tmp_path)


def test_load_cards_rejects_duplicate_ids(tmp_path):
    card = valid()
    data = json.dumps(card)
    (tmp_path / f"{card['id']}.json").write_text(data, encoding="utf-8")
    (tmp_path / "wrong.json").write_text(data, encoding="utf-8")
    with pytest.raises(ValueError, match=r"duplicate id checking_claims\.negation"):
        load_cards(tmp_path)


@pytest.mark.parametrize(
    "field,value", [("status", "absent"), ("id", "bad ID"), ("defence", []), ("origin", 1)]
)
def test_invalid_card_fields(field, value):
    assert any(field in message for message in validate_card(valid() | {field: value}))


@pytest.mark.parametrize(
    "field, fragment",
    [
        ("status", '"status": "mapped", "status": "generated"'),
        ("name", '"name": NaN, "name": "Negation"'),
    ],
)
def test_loader_rejects_ambiguous_json(tmp_path, field, fragment):
    card = valid()
    path = tmp_path / "checking_claims.negation.json"
    data = json.dumps(card).replace(f'"{field}": {json.dumps(card[field])}', fragment)
    path.write_text(data)
    with pytest.raises(ValueError, match="duplicate|NaN"):
        load_cards(tmp_path)
