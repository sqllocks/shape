"""Experimental offline acceptance fixture for claim-verification scoring.

Only shipped generation APIs and the shipped scoring command produce the artifacts.
Synthetic fixtures stress-test engines; they are not human-labelled accuracy evidence.
"""

from __future__ import annotations

import argparse
import contextlib
import datetime as dt
import hashlib
import io
import json
from pathlib import Path

import pyarrow as pa
from shape_claims.corruptions import KINDS, ClaimCorruption, ClaimPlan
from shape_claims.difficulty import with_difficulty
from shape_claims.render import dumps, render
from shape_claims.splits import partition
from shape_claims.structure import omitted_facts, structure

from shape.cli.main import main as shape_main
from shape.generation.schema import Relationship


def generate(rows=200, seed=42):
    """Generate 10 * rows items, including all shipped corruption kinds."""
    facts = pa.table(
        {
            "id": list(range(rows)),
            "subject": [f"synthetic-subject-{i}" for i in range(rows)],
            "swapped": [10 + i for i in range(rows)],
            "magnitude": [float(20 + i) for i in range(rows)],
            "offset": [30 + i for i in range(rows)],
            "quantifier": ["all", "some", "none"] * (rows // 3) + ["all"] * (rows % 3),
            "enabled": [bool(i % 2) for i in range(rows)],
            "as_of": [dt.date(2025, 1, 1) + dt.timedelta(days=i) for i in range(rows)],
            "weeks": [2 + i for i in range(rows)],
            "role_id": list(range(rows)),
        }
    )
    columns = ("swapped", "magnitude", "offset", "subject", "quantifier", "enabled", "as_of")
    plan = ClaimPlan(
        tuple(
            ClaimCorruption(
                kind, "facts", column, rate=0.5, difficulty=3 if kind == "unit_or_magnitude" else 1
            )
            for kind, column in zip(KINDS, columns, strict=True)
        ),
        keys={"facts": "id"},
    )
    plan = with_difficulty(plan, 3)
    items = render(
        {"facts": facts},
        plan,
        seed=seed,
        subject_column="subject",
        entity_fact_columns={"facts": "offset"},
    )
    parents = pa.table(
        {
            "id": list(range(rows)),
            "subject": [f"synthetic-role-{i}" for i in range(rows)],
            "level": [5 + i for i in range(rows)],
        }
    )
    for name in ("joined", "partial", "near_miss"):
        controls = render(
            {name: facts},
            ClaimPlan((ClaimCorruption("off_by_one_or_rounding", name, "offset", rate=0),)),
            seed=seed,
            subject_column="subject",
        )
        options = (
            {
                "relationship": Relationship("role", "roles", name, ["id"], ["role_id"]),
                "parent_field": "level",
                "padding": 1,
            }
            if name == "joined"
            else {"second_field": "weeks", "partial_support": True, "padding": 1}
            if name == "partial"
            else {"distractor": True, "padding": 1}
        )
        if name == "joined":
            # Keep the fixture size fixed while exercising both supported and omitted evidence.
            midpoint = len(controls) // 2
            items.extend(structure(controls[:midpoint], {name: facts, "roles": parents}, **options))
            items.extend(omitted_facts(controls[midpoint:]))
        else:
            items.extend(structure(controls, {name: facts, "roles": parents}, **options))
    return partition(items)


def noise_ids(items):
    """Exactly 10% wrong, selected by a fixed hash seed independent of item order."""
    if len(items) % 10:
        raise ValueError("acceptance set size must be divisible by 10")
    ordered = sorted(
        (item["id"] for item in items),
        key=lambda key: (hashlib.sha256(f"noise-seed-1729:{key}".encode()).digest(), key),
    )
    return set(ordered[: len(items) // 10])


def engines(items):
    """Return four deterministic reference verdict files using the documented schema."""
    noise = noise_ids(items)
    output = {name: [] for name in ("always_supported", "oracle", "inverted", "noisy_oracle")}
    for item in sorted(items, key=lambda row: row["id"]):
        truth = item["label"]
        wrong = "contradicted" if truth == "supported" else "supported"
        choices = ("supported", truth, wrong, wrong if item["id"] in noise else truth)
        for name, verdict in zip(output, choices, strict=True):
            output[name].append({"id": item["id"], "seed": item["seed"], "verdict": verdict})
    return output


def scoring_command(items_path, verdict_path, compare=None):
    """Invoke the shipped shape claims score command, retaining its exact JSON text."""
    arguments = ["claims", "score", str(items_path), str(verdict_path)]
    if compare is not None:
        arguments += ["--compare", str(compare)]
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = shape_main(arguments)
    if code != 0:
        raise AssertionError(f"shape {' '.join(arguments)}: exit {code}: {err.getvalue()}")
    return out.getvalue()


def write_run(directory, rows=200, seed=42):
    """Write items, four verdict files, scores and a same-seed comparison."""
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    items = generate(rows, seed)
    item_path = directory / "items.jsonl"
    item_path.write_text(dumps(items), encoding="utf-8", newline="\n")
    verdicts = engines(items)
    scores = {}
    for name, records in verdicts.items():
        path = directory / f"{name}.jsonl"
        path.write_text(dumps(records), encoding="utf-8", newline="\n")
        scores[name] = scoring_command(item_path, path)
        (directory / f"{name}.score.json").write_text(scores[name], encoding="utf-8")
    comparison = scoring_command(
        item_path, directory / "noisy_oracle.jsonl", directory / "oracle.jsonl"
    )
    (directory / "comparison.json").write_text(comparison, encoding="utf-8")
    return items, verdicts, scores, comparison


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()
    generated, _, _, _ = write_run(args.output, seed=args.seed)
    print(json.dumps({"experimental": True, "items": len(generated), "seed": args.seed}))
