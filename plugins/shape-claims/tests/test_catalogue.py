from collections import Counter
from importlib import import_module

from shape_claims.corruptions import KINDS
from shape_claims.registry import load_cards


def test_catalogue_loads_and_has_91_cards():
    assert len(load_cards()) == 91


def test_area_counts():
    counts = Counter(card["area"] for card in load_cards().values())
    assert counts == {
        "request": 12,
        "finding_sources": 13,
        "judging_sources": 6,
        "checking_claims": 16,
        "writing": 6,
        "tasks": 5,
        "diagrams": 4,
        "answers_grading": 4,
        "growth": 7,
        "people": 5,
        "machine": 6,
        "tests": 4,
        "outside_world": 3,
    }


def test_generated_cards_are_exactly_the_existing_kinds():
    generated = {card["id"] for card in load_cards().values() if card["status"] == "generated"}
    assert generated == {f"checking_claims.{kind.replace('_', '-')}" for kind in KINDS}


def test_generated_entry_points_resolve():
    cards = load_cards()
    for kind in KINDS:
        card = cards[f"checking_claims.{kind.replace('_', '-')}"]
        assert card["generator"] == f"shape_claims.corruptions:{kind}"
        module, _, entry = card["generator"].partition(":")
        assert entry in import_module(module).KINDS
