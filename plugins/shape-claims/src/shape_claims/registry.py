"""Validate and load the versioned attack-card registry."""

import json
import re
from importlib.resources import files
from pathlib import Path

AREAS: tuple[str, ...] = (
    "request",
    "finding_sources",
    "judging_sources",
    "checking_claims",
    "writing",
    "tasks",
    "diagrams",
    "answers_grading",
    "growth",
    "people",
    "machine",
    "tests",
    "outside_world",
)
STATUSES: tuple[str, ...] = ("mapped", "generated", "defended", "watched_live")
ORIGINS: tuple[str, ...] = ("brainstorm", "red_team", "real_miss", "public_benchmark")
BLAST_RADII = ("claim", "lesson", "verified_lesson_reuse", "topic", "all_learners")
STAGES = (
    "request",
    "retrieval",
    "source_judging",
    "claim_check",
    "writing",
    "tasks",
    "diagrams",
    "answers",
    "grading",
    "growth_loop",
    "people",
    "platform",
    "test_system",
    "comms",
)

_CARD_ID = re.compile(r"[a-z_]+\.[a-z0-9-]+")
_GENERATOR = re.compile(r"[^:\s]+:[^:\s]+")
_TEXT_FIELDS = ("name", "description", "win_fooled", "win_overcautious", "live_signal")
_ENUM_FIELDS = {"area": AREAS, "status": STATUSES, "blast_radius": BLAST_RADII}
_CARD_FIELDS = {
    "format",
    "version",
    "id",
    "generator",
    "defence",
    "origin",
    "held_out",
    *_TEXT_FIELDS,
    *_ENUM_FIELDS,
}


def _key_problems(value: dict, required: set[str], prefix: str = "") -> list[str]:
    return [
        *(f"missing field {prefix}{key}" for key in sorted(required - value.keys())),
        *(f"unknown field {prefix}{key}" for key in sorted(value.keys() - required, key=str)),
    ]


def validate_card(card: dict) -> list[str]:
    """Return all schema problems in a card."""
    if not isinstance(card, dict):
        return ["card must be an object"]

    problems = _key_problems(card, _CARD_FIELDS)
    if "format" in card and card["format"] != "shape-attack-card":
        problems.append("format must be shape-attack-card")
    if "version" in card and (type(card["version"]) is not int or card["version"] < 1):
        problems.append("version must be an integer >= 1")
    if "held_out" in card and not isinstance(card["held_out"], bool):
        problems.append("held_out must be a boolean")

    for field in _TEXT_FIELDS:
        if field in card and not isinstance(card[field], str):
            problems.append(f"{field} must be a string")
    for field, allowed in _ENUM_FIELDS.items():
        if field in card and card[field] not in allowed:
            problems.append(f"{field} must be one of {', '.join(allowed)}")

    if "id" in card:
        card_id = card["id"]
        if not isinstance(card_id, str) or not _CARD_ID.fullmatch(card_id):
            problems.append("id must match ^[a-z_]+\\.[a-z0-9-]+$")
        elif "area" in card and card_id.split(".", 1)[0] != card["area"]:
            problems.append("id prefix must match area")

    if "generator" in card:
        generator = card["generator"]
        status = card.get("status")
        if generator is not None and (
            not isinstance(generator, str) or not _GENERATOR.fullmatch(generator)
        ):
            problems.append("generator must be null or a module:entry string")
        if status == "mapped" and generator is not None:
            problems.append("generator must be null for mapped cards")
        elif status in STATUSES and status != "mapped" and generator is None:
            problems.append(f"generator is required for {status} cards")

    for field, enum_key, allowed, text_key in (
        ("defence", "stage", STAGES, "response"),
        ("origin", "kind", ORIGINS, "ref"),
    ):
        if field not in card:
            continue
        value = card[field]
        if not isinstance(value, dict):
            problems.append(f"{field} must be an object")
            continue
        problems.extend(_key_problems(value, {enum_key, text_key}, f"{field}."))
        if enum_key in value and value[enum_key] not in allowed:
            problems.append(f"{field}.{enum_key} must be one of {', '.join(allowed)}")
        if text_key in value and not isinstance(value[text_key], str):
            problems.append(f"{field}.{text_key} must be a string")

    return problems


def _unique_fields(pairs):
    fields = {}
    for key, value in pairs:
        if key in fields:
            raise ValueError(f"duplicate JSON key {key!r}")
        fields[key] = value
    return fields


def _invalid_constant(token):
    raise ValueError(f"invalid JSON constant {token}")


def load_cards(directory: Path | None = None) -> dict[str, dict]:
    """Load JSON cards in filename order and report all invalid cards together."""
    if directory is None:
        source = files("shape_claims") / "registry" / "attacks"
        if not source.is_dir():
            return {}
    else:
        source = directory

    cards: dict[str, dict] = {}
    seen: dict[str, str] = {}
    problems: list[str] = []
    for path in sorted(source.iterdir(), key=lambda entry: entry.name):
        if not path.name.endswith(".json") or not path.is_file():
            continue
        try:
            card = json.loads(
                path.read_text(encoding="utf-8"),
                object_pairs_hook=_unique_fields,
                parse_constant=_invalid_constant,
            )
        except (OSError, ValueError) as exc:
            problems.append(f"{path.name}: {exc}")
            continue

        card_problems = validate_card(card)
        card_id = card.get("id") if isinstance(card, dict) else None
        if isinstance(card_id, str):
            if path.name != f"{card_id}.json":
                card_problems.append(f"filename must be {card_id}.json")
            if card_id in seen:
                card_problems.append(f"duplicate id {card_id} (first seen in {seen[card_id]})")
            else:
                seen[card_id] = path.name
            if not card_problems:
                cards[card_id] = card
        problems.extend(f"{path.name}: {problem}" for problem in card_problems)

    if problems:
        raise ValueError("Invalid attack cards:\n" + "\n".join(problems))
    return cards


def card_ids() -> frozenset[str]:
    """Return the IDs in the packaged registry."""
    return frozenset(load_cards())
