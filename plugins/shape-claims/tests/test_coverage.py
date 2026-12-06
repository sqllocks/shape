"""Coverage reports for the experimental attack registry."""

import argparse
import json

import pytest
from shape_claims import registry
from shape_claims.cli import ClaimsCommand
from shape_claims.registry import AREAS, STATUSES, load_cards


def test_coverage_counts_catalogue():
    from shape_claims.coverage import coverage

    cards = load_cards()
    report = coverage(dict(reversed(list(cards.items()))))
    assert report["format"] == "shape-attack-coverage"
    assert report["version"] == 1
    assert report["experimental"] is True
    assert report["total"] == 91
    assert report["by_area"]["checking_claims"]["generated"] == 7
    assert len(report["missing_generator"]) == 84
    assert report["missing_generator"] == sorted(
        card_id for card_id, card in cards.items() if card["generator"] is None
    )


def test_every_area_and_status_present_with_zero():
    from shape_claims.coverage import coverage

    report = coverage({})
    assert report["by_area"] == {area: dict.fromkeys(STATUSES, 0) for area in AREAS}
    assert report["total"] == 0


def test_coverage_lists_held_out_in_id_order():
    from shape_claims.coverage import coverage

    cards = load_cards()
    card_ids = sorted(cards, reverse=True)[:2]
    selected = {card_id: {**cards[card_id], "held_out": True} for card_id in card_ids}
    assert coverage(selected)["held_out"] == sorted(card_ids)


def test_markdown_has_13_area_rows():
    from shape_claims.coverage import coverage, render_markdown

    rows = render_markdown(coverage({})).splitlines()
    assert len(rows[2:]) == 13
    cells = [line.strip("|").split("|") for line in rows]
    assert [cell.strip() for cell in cells[0][1:]] == list(STATUSES)
    assert [row[0].strip() for row in cells[2:]] == list(AREAS)
    assert all([cell.strip() for cell in row[1:]] == ["0"] * len(STATUSES) for row in cells[2:])


@pytest.mark.parametrize("error", [ValueError, OSError])
def test_cli_coverage_exit_codes(monkeypatch, capsys, error):
    parser = argparse.ArgumentParser()
    command = ClaimsCommand()
    command.configure(parser)

    args = parser.parse_args(["coverage"])
    assert command.run(args) == 0
    assert json.loads(capsys.readouterr().out)["total"] == 91

    assert command.run(parser.parse_args(["coverage", "--format", "markdown"])) == 0
    assert "checking_claims" in capsys.readouterr().out

    def fail():
        raise error("cannot load registry")

    monkeypatch.setattr(registry, "load_cards", fail)
    assert command.run(args) == 2
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "cannot load registry" in captured.err
