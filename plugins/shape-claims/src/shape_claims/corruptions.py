"""Experimental claim corruptions, labelled against immutable synthetic facts."""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import math
import random
from dataclasses import dataclass, field
from typing import Any

import pyarrow as pa

from shape.chaos.groundtruth import ChaosOutcome, _jsonable

KINDS = (
    "value_swap",
    "unit_or_magnitude",
    "off_by_one_or_rounding",
    "entity_swap",
    "quantifier_flip",
    "negation",
    "stale_value",
)
GENERATOR_VERSION = 1


def _value(value: Any) -> Any:
    if isinstance(value, dict):
        return {key: _value(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_value(item) for item in value]
    return _jsonable(value)


def _swap_pairs(values: list[Any], selected: list[int]) -> list[tuple[int, int]]:
    if len(selected) % 2:
        raise ValueError("swap needs an even selected row count")
    remaining = selected.copy()
    pairs = []
    while remaining:
        row = remaining.pop()
        donor = next((j for j in remaining if values[j] != values[row]), None)
        if donor is None:
            break
        remaining.remove(donor)
        pairs.append((row, donor))
    else:
        # Preserve the pairing of already valid seeded runs.
        return pairs

    groups: list[list[int]] = []
    for row in selected:
        group = next((group for group in groups if values[group[0]] == values[row]), None)
        if group is None:
            groups.append([row])
        else:
            group.append(row)
    half = len(selected) // 2
    if any(len(group) > half for group in groups):
        raise ValueError("swap needs distinct values in selected rows")
    # In grouped order, indices half a list apart must have different values.
    grouped = [row for group in groups for row in group]
    return list(zip(grouped[:half], grouped[half:], strict=True))


@dataclass(frozen=True)
class ClaimCorruption:
    """Experimental explicit fact target. Rate selects round(rows * rate) candidates.

    Difficulty is the positive magnitude: multiplier for unit_or_magnitude, additive
    offset for off_by_one_or_rounding, past days for stale_value, otherwise 1.
    Swaps need at least two distinct values. Quantifiers mean a closed, nonempty scope.
    """

    kind: str
    table: str
    column: str
    rate: float = 1.0
    difficulty: float = 1.0

    def __post_init__(self) -> None:
        if self.kind not in KINDS:
            raise ValueError(f"unknown claim corruption: {self.kind}")
        if isinstance(self.rate, bool) or not math.isfinite(self.rate) or not 0 <= self.rate <= 1:
            raise ValueError("claim rate must be finite and between 0 and 1")
        if (
            isinstance(self.difficulty, bool)
            or not math.isfinite(self.difficulty)
            or self.difficulty <= 0
        ):
            raise ValueError("claim difficulty must be finite and positive")
        if self.kind == "unit_or_magnitude" and self.difficulty == 1:
            raise ValueError("unit_or_magnitude needs a multiplier other than 1")
        if self.kind == "stale_value" and not float(self.difficulty).is_integer():
            raise ValueError("stale_value needs whole days")
        if self.kind in {"value_swap", "entity_swap", "quantifier_flip", "negation"}:
            if self.difficulty != 1:
                raise ValueError(f"{self.kind} difficulty is 1")


@dataclass(frozen=True)
class ClaimPlan:
    """Experimental callable for corrupt_tables(claim_corruptor=...).

    Each table/column may occur once. No changed cell may overlap an existing chaos
    record. Other targets have independent random streams, regardless of plan order.
    """

    corruptions: tuple[ClaimCorruption, ...]
    keys: dict[str, str] = field(default_factory=dict)

    def __call__(self, outcome: ChaosOutcome) -> ChaosOutcome:
        tables = dict(outcome.tables)
        records = list(outcome.records)
        applied = list(outcome.applied)
        targets: set[tuple[str, str]] = set()
        for spec in self.corruptions:
            target = (spec.table, spec.column)
            if target in targets:
                raise ValueError("one corruption per claim column is required")
            targets.add(target)
            if any(r["table"] == spec.table and r["column"] == spec.column for r in records):
                raise ValueError("claim target overlaps an existing change")
            table = tables[spec.table]
            values = table[spec.column].to_pylist()
            # Explicit keys support non-first-column primary keys.
            keys = self.keys.get(spec.table, table.column_names[0])
            if spec.column == keys:
                raise ValueError("claim corruptions cannot target the immutable row key")
            key_values = table[keys].to_pylist()
            if any(v is None for v in key_values) or len(set(key_values)) != len(key_values):
                raise ValueError("claim keys must be unique and non-null")
            material = json.dumps([outcome.seed, outcome.batch, spec.kind, *target])
            rng = random.Random(int.from_bytes(hashlib.sha256(material.encode()).digest(), "big"))
            candidates = [i for i, value in enumerate(values) if value is not None]
            rng.shuffle(candidates)
            selected = candidates[: round(len(values) * spec.rate)]
            changes: dict[int, tuple[Any, int | None]] = {}
            if spec.kind in {"value_swap", "entity_swap"}:
                for row, donor in _swap_pairs(values, selected):
                    changes[row] = (values[donor], donor)
                    changes[donor] = (values[row], row)
            else:
                for row in selected:
                    old = values[row]
                    if spec.kind in {"unit_or_magnitude", "off_by_one_or_rounding"}:
                        if isinstance(old, bool) or not isinstance(old, (int, float)):
                            raise ValueError("numeric corruption needs integer or float facts")
                        new = (
                            old * spec.difficulty
                            if spec.kind == "unit_or_magnitude"
                            else old + spec.difficulty
                        )
                        if isinstance(old, int):
                            if not float(new).is_integer():
                                raise ValueError("integer fact requires an integral result")
                            new = int(new)
                        if not math.isfinite(new):
                            raise ValueError("numeric result must be finite")
                    elif spec.kind == "stale_value":
                        if not isinstance(old, (dt.date, dt.datetime)):
                            raise ValueError("stale_value needs a date or timestamp")
                        new = old - dt.timedelta(days=spec.difficulty)
                    elif spec.kind == "negation":
                        if not isinstance(old, bool):
                            raise ValueError("negation needs a boolean fact")
                        new = not old
                    else:
                        if old not in {"all", "some", "none"}:
                            raise ValueError("quantifier_flip needs all, some or none")
                        new = "all" if old == "none" else "none"
                    if new == old:
                        raise ValueError("claim corruption would not change the fact")
                    changes[row] = (new, None)
            new_values = list(values)
            for row, (new, _) in changes.items():
                new_values[row] = new
            converted = pa.array(new_values, type=table[spec.column].type)
            for row in sorted(changes):
                _, donor = changes[row]
                new = converted[row].as_py()
                if new == values[row]:
                    raise ValueError("Arrow conversion would not change the fact")
                if isinstance(new, float) and not math.isfinite(new):
                    raise ValueError("corrupted numeric facts must be finite")
                label = (
                    "outdated"
                    if spec.kind == "stale_value"
                    else "mismatched_evidence"
                    if spec.kind == "entity_swap"
                    else "contradicted"
                )
                records.append(
                    {
                        "record": "change",
                        "scope": "row",
                        "seed": outcome.seed,
                        "batch": outcome.batch,
                        "table": spec.table,
                        "row": row,
                        "key": _value(key_values[row]),
                        "column": spec.column,
                        "before": _value(values[row]),
                        "after": _value(new),
                        "kind": spec.kind,
                        "label": label,
                        "difficulty": spec.difficulty,
                        "source_row": donor,
                        "source_key": None if donor is None else _value(key_values[donor]),
                        "generator_version": GENERATOR_VERSION,
                    }
                )
            tables[spec.table] = table.set_column(
                table.column_names.index(spec.column),
                table.schema.field(spec.column),
                converted,
            )
            applied.append(
                {
                    "kind": spec.kind,
                    "table": spec.table,
                    "column": spec.column,
                    "rows": len(changes),
                    "difficulty": spec.difficulty,
                }
            )
        return ChaosOutcome(
            tables,
            records,
            applied,
            outcome.seed,
            outcome.batch,
            outcome.corruptions,
            outcome.rows_in,
            outcome.input_provenance,
        )
