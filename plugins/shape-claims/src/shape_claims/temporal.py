"""Explicit conversion of temporal columns in experimental claim input."""

from __future__ import annotations

import datetime as dt
import re
from typing import Any

import pyarrow as pa

_DATE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
_TIMESTAMP = re.compile(
    r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}"
    r"(?::[0-9]{2}(?:\.[0-9]{1,6})?)?(?:Z|[+-](?:[01][0-9]|2[0-3]):[0-5][0-9])?"
)


def _parse(value: Any, kind: str, path: str, number: int) -> dt.date | dt.datetime | None:
    if value is None:
        return None
    pattern = _DATE if kind == "date" else _TIMESTAMP
    parse = dt.date.fromisoformat if kind == "date" else dt.datetime.fromisoformat
    if isinstance(value, str) and pattern.fullmatch(value):
        try:
            parsed = parse(value)
            if isinstance(parsed, dt.datetime) and parsed.utcoffset() is not None:
                parsed = parsed.astimezone(dt.UTC)
            return parsed
        except (OverflowError, ValueError):
            pass
    raise ValueError(f"{path} row {number}: expected ISO 8601 {kind} or null")


def _temporal_array(values: list[Any], kind: str, path: str) -> pa.Array:
    if kind not in ("date", "timestamp"):
        raise ValueError(f"{path}: column type must be date or timestamp")
    parsed = [_parse(value, kind, path, i) for i, value in enumerate(values, 1)]
    if kind == "date":
        return pa.array(parsed, type=pa.date32())
    offset_kinds = {
        value.utcoffset() is not None for value in parsed if isinstance(value, dt.datetime)
    }
    if len(offset_kinds) > 1:
        raise ValueError(f"{path}: cannot mix timestamps with and without offsets")
    return pa.array(parsed, type=pa.timestamp("us", tz="UTC" if True in offset_kinds else None))


def input_tables(tables: dict[str, Any], column_types: Any) -> dict[str, pa.Table]:
    """Build Arrow tables, converting explicitly declared date and timestamp fields."""
    if not isinstance(column_types, dict):
        raise ValueError("column_types must map table names to column declarations")
    for table, declarations in column_types.items():
        if table not in tables:
            raise ValueError(f"column_types: unknown table {table!r}")
        if not isinstance(declarations, dict):
            raise ValueError(f"column_types.{table} must map column names to types")

    result = {}
    for name, rows in tables.items():
        declarations = column_types.get(name, {})
        if not declarations:
            result[name] = pa.Table.from_pylist(rows)
            continue
        if not isinstance(rows, list) or any(not isinstance(row, dict) for row in rows):
            raise ValueError(f"{name}: expected an array of row objects")

        arrays = {}
        for column, kind in declarations.items():
            if rows and column not in rows[0]:
                raise ValueError(f"column_types.{name}: unknown column {column!r}")
            path = f"{name}.{column}"
            arrays[column] = _temporal_array([row.get(column) for row in rows], kind, path)

        # Skip inference on declared columns, including those that are entirely null.
        inferred = pa.Table.from_pylist(
            [
                {column: None if column in arrays else value for column, value in row.items()}
                for row in rows
            ]
        )
        if not rows:
            result[name] = pa.table(arrays)
            continue
        for column, values in arrays.items():
            inferred = inferred.set_column(inferred.column_names.index(column), column, values)
        result[name] = inferred
    return result
