"""``format_schema``: the JSON Schemas Shape's readers validate their input with (bridge 1.1).

``FORMATS`` lists the schemas exposed by the bridge. ``OUTPUT_SCHEMAS`` names additional
schemas shipped for clients to validate command results directly. The shipped-file test checks
both tables.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from importlib import resources
from typing import Any

from shape.bridge.context import Context
from shape.bridge.handlers.common import ANY, INT, STR, STRS, mapping, nullable, obj
from shape.bridge.protocol import BridgeError
from shape.bridge.spec import Arg, Command, minor_of


@dataclass(frozen=True)
class Format:
    """A published format. ``format`` is the document's own ``format`` value, ``None`` for a
    document that identifies itself by ``schema_version`` only; ``version`` is its version."""

    file: str
    format: str | None
    version: int
    reader: str
    #: The version that added the name. A request served as an older one does not know it, unless
    #: ``before`` is set: then it gets that format under the same name, as it always did.
    since: str = "1.1"
    before: Format | None = None


FORMATS: dict[str, Format] = {
    "design-input": Format("design-input-v1.json", "shape-design", 1, "shape.design.load_design"),
    "generation-schema": Format(
        "generation-schema-v1.json",
        "shape-generation-schema",
        1,
        "shape.generation.schema.GenSchema",
    ),
    "decisions": Format(
        "decisions-v2.schema.json",
        "shape-decisions",
        2,
        "shape.proposals.DecisionFile",
        since="1.2",
        before=Format(
            "decisions-v1.schema.json", "shape-decisions", 1, "shape.proposals.DecisionFile"
        ),
    ),
    "project": Format(
        "shape-project-v1.schema.json", "shape-project", 1, "shape.project.load_project"
    ),
    "model": Format("shape-v2.schema.json", None, 2, "shape.spec.model"),
    "model-v1": Format("shape-v1.schema.json", None, 1, "shape.spec.migrate"),
    "model-v1-ga": Format("shape-v1-ga.schema.json", None, 1, "shape.spec.migrate"),
    "profile-engine": Format("profile-engine-v1.schema.json", None, 1, "shape.profile.engine"),
    "mutation-plan": Format(
        "shape-mutation-plan-v1.schema.json",
        "shape-mutation-plan",
        1,
        "shape.rules.mutation_test",
        since="1.2",
    ),
    "mutation-report": Format(
        "shape-mutation-report-v1.schema.json",
        "shape-mutation-report",
        1,
        "shape.rules.mutation_test",
        since="1.2",
    ),
    "incidents": Format(
        "shape-incidents-v1.schema.json", "shape-incidents", 1, "shape.rules.backtest", since="1.2"
    ),
    "backtest-report": Format(
        "shape-backtest-report-v1.schema.json",
        "shape-backtest-report",
        1,
        "shape.rules.backtest",
        since="1.2",
    ),
    "generation-spec": Format(
        "generation-spec-v1.schema.json",
        "shape-generation-schema",
        1,
        "shape.generation.spec_edit.SpecDocument",
        since="1.2",
    ),
    "plugin-allowlist": Format(
        "plugin-allowlist-v1.schema.json",
        "shape-plugin-allowlist",
        1,
        "shape.plugins.trust",
        since="1.2",
    ),
    "scorecard": Format(
        "scorecard-v2.schema.json", "shape-scorecard", 2, "shape.quality.scorecard", since="1.2"
    ),
    "scorecard-v1": Format(
        "scorecard-v1.schema.json", "shape-scorecard", 1, "shape.quality.scorecard", since="1.2"
    ),
    "planned-changes": Format(
        "shape-planned-changes-v1.schema.json",
        "shape-planned-changes",
        1,
        "shape.project.changes",
        since="1.2",
    ),
    "skew-report": Format(
        "skew-report-v1.schema.json",
        "shape-skew-report",
        1,
        "shape.quality.training_skew",
        since="1.2",
    ),
    # INT-18: the schemas of W3-13 and W3-12
    "consumer-contract": Format(
        "shape-consumer-contract-v1.schema.json",
        "shape-consumer-contract",
        1,
        "shape.consumers.contract",
        since="1.2",
    ),
    "consumer-check": Format(
        "shape-consumer-check-v1.schema.json",
        "shape-consumer-check",
        1,
        "shape.consumers.check",
        since="1.2",
    ),
    "parity-report": Format(
        "shape-parity-report-v1.schema.json",
        "shape-parity-report",
        1,
        "shape.parity.report",
        since="1.2",
    ),
    "reference-pack": Format(
        "reference-pack-v1.schema.json",
        "shape-reference-pack",
        1,
        "shape.refpacks.packs",
        since="1.2",
    ),
}


OUTPUT_SCHEMAS = {
    "data-dictionary": "shape-data-dictionary-v1.schema.json",
    "diff-result": "shape-diff-result-v1.schema.json",
}


def named_files() -> set[str]:
    """Every named schema file, including older forms of bridge formats."""
    return (
        {f.file for f in FORMATS.values()}
        | {f.before.file for f in FORMATS.values() if f.before is not None}
        | set(OUTPUT_SCHEMAS.values())
    )


def formats_at(minor: int) -> dict[str, Format]:
    """The formats a request served as ``1.<minor>`` knows, each as that version gave it."""
    out: dict[str, Format] = {}
    for name, known in FORMATS.items():
        if minor_of(known.since) <= minor:
            out[name] = known
        elif known.before is not None:
            out[name] = known.before
    return out


def shipped_files() -> list[str]:
    """The schema files shipped in ``shape/schemas``."""
    folder = resources.files("shape").joinpath("schemas")
    return sorted(p.name for p in folder.iterdir() if p.name.endswith(".json"))


def cmd_format_schema(args: dict[str, Any], ctx: Context) -> dict[str, Any]:
    name = args.get("name")
    table = formats_at(ctx.minor)
    if name is None:
        return {"names": sorted(table)}
    known = table.get(str(name))
    if known is None:
        raise BridgeError(
            "input.unknown_format",
            f"no published format named {name!r} (formats: {', '.join(sorted(table))})",
            "call format_schema without a name for the list",
        )
    text = resources.files("shape").joinpath("schemas", known.file).read_text("utf-8")
    return {
        "name": str(name),
        "format": known.format,
        "version": known.version,
        "schema": json.loads(text),
    }


COMMANDS = [
    Command(
        "format_schema",
        "List the formats Shape reads, or give the JSON Schema of one.",
        {
            "name": Arg(
                "string",
                "a format name; without it the result lists the names available "
                "(`design-input`, `generation-schema`, `decisions`, `project`, ...)",
            )
        },
        obj(
            {},
            {
                "names": STRS,
                "name": STR,
                "format": nullable(STR),
                "version": INT,
                "schema": mapping(ANY),
            },
        ),
        cmd_format_schema,
        since="1.1",
    )
]
