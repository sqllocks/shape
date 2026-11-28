"""Keep command-specific documentation status labels in sync with the CLI."""

from __future__ import annotations

import re
from pathlib import Path

from shape.cli.main import _build_parser
from shape.cli.stability import _subparsers, level

DOCS = Path(__file__).resolve().parents[2] / "docs"
STATUS = re.compile(r"^\s*\*{0,2}Status:\s*\*{0,2}(\w+)\b(.*)$", re.IGNORECASE)
COMMAND = re.compile(r"\bshape ([a-z][a-z0-9-]*)\b")
TITLE_COMMAND = re.compile(r"`(shape [^`]+)`")
LABELS = {"available": "stable", "stable": "stable", "experimental": "experimental"}
EXCEPTIONS = {
    # The existing page label covers the registry and the safe profile workflow.
    ("REGISTRY.md", "registry", "experimental"),
    # This page covers verify, quarantine and the same gates used by check.
    ("VERIFY.md", "verify", "experimental"),
}


def test_command_page_status_matches_cli() -> None:
    parser = _subparsers(_build_parser())  # type: ignore[no-untyped-call]
    assert parser is not None
    commands = parser.choices.keys()
    mismatches: dict[tuple[str, str, str], str] = {}

    for page in sorted(DOCS.rglob("*.md")):
        if page.is_relative_to(DOCS / "plans" / "lane_status"):
            continue  # These lines report implementation progress.
        title = ""
        for line in page.read_text(encoding="utf-8").splitlines():
            if line.startswith("# ") and not title:
                title = line
            elif line.startswith(("#", "```", "~~~")):
                break
            status = STATUS.match(line)
            if status is None:
                continue
            label = status[1].lower()
            named = set(COMMAND.findall(status[2]))
            for command_text in TITLE_COMMAND.findall(title):
                named.update(COMMAND.findall(command_text))
            for command in sorted(named & commands):
                expected = level(command)
                if LABELS.get(label) != expected:
                    mismatches[page.relative_to(DOCS).as_posix(), command, label] = expected
            break

    unexpected = [
        f"{page}: shape {command} is {mismatches[page, command, label]}, status says {label}"
        for page, command, label in mismatches.keys() - EXCEPTIONS
    ]
    stale = [
        f"{page}: remove the status exception for shape {command} ({label})"
        for page, command, label in EXCEPTIONS - mismatches.keys()
    ]
    assert not (unexpected or stale), "\n".join(sorted(unexpected + stale))
