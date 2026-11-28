"""Byte fixtures captured from the three writers before their consolidation."""

from pathlib import Path
from typing import Any

import pyarrow as pa  # type: ignore[import-untyped]
import pytest

from shape.builtins.sinks.sql import SqlSink
from shape.contracts.emit import emit
from shape.design.ddl import _emit_ddl, emit_ddl
from shape.design.result import Column, ForeignKey, SchemaDesign, Table

_DIALECTS = ("tsql", "tsql-fabric-warehouse", "postgres", "mysql")
_FIXTURES = Path(__file__).parent / "fixtures" / "ddl_writers"
_SCHEMA = """app'."`]"""
_QUOTED = 'quoted"]`'


def _contract(dialect: str) -> bytes:
    long = "名" * 51
    doc = {
        "tables": {
            f"order{_QUOTED}": {
                "columns": {
                    "id": {"dtype": "integer", "nullable": False, "unique": True, "min": 1},
                    "ratio": {"dtype": "float", "min": -3.5, "max": 10},
                    "inferred": {"max": 9},
                    "flag": {"dtype": "boolean", "allowed_values": [True, False, None]},
                    "day": {"dtype": "date"},
                    "instant": {"dtype": "datetime"},
                    _QUOTED: {
                        "dtype": "string",
                        "allowed_values": ["O'Reilly\\path", "first\nGO\nlast", None],
                    },
                    "email": {"pattern": "email", "regex": r"\w+@\w+\.com"},
                    long: {"unique": True, "allowed_values": ["x" * 260]},
                },
                "required_columns": ["id", "last"],
                "allow_extra_columns": False,
                "row_count": {"min": 1},
            },
            "order": {"columns": {"line_id": {"unique": True}}},
            "order_line": {"columns": {"id": {"unique": True}}},
        }
    }
    return emit(doc, "ddl", dialect=dialect).text.encode("utf-8")


def _design(dialect: str, case: str) -> bytes:
    parent = "parent" + "名" * 45
    child = f"child{_QUOTED}"
    design = SchemaDesign(
        "frozen\nfixture",
        "3nf",
        (
            Table(
                child,
                "relation\nchild",
                (
                    Column("id", "integer"),
                    Column(_QUOTED, max_length=32),
                    Column("parent_id", "integer", nullable=False),
                    Column("description"),
                    Column("wide", max_length=8001),
                    Column("amount", "decimal"),
                    Column("count", "decimal", precision=9, scale=0),
                    Column("instant", "timestamp"),
                    Column("flag", "boolean"),
                    Column("token", "uuid"),
                    Column("ratio", "float"),
                    Column("day", "date"),
                    Column("clock", "time"),
                    Column("contents", "binary"),
                ),
                ("id", _QUOTED),
                (
                    ForeignKey(("parent_id", _QUOTED), parent, ("id", _QUOTED)),
                    ForeignKey(("parent_id",), child, ("id",)),
                ),
            ),
            Table(
                parent,
                "relation",
                (Column("id", "integer"), Column(_QUOTED, max_length=32)),
                ("id", _QUOTED),
            ),
        ),
    )
    if case == "design-legacy":
        sql = _emit_ddl(design, dialect, schema_name=_SCHEMA, drop=True, _legacy_design_types=True)
    elif case == "design-no-drop-no-go":
        sql = emit_ddl(design, dialect, go=False)
    else:
        sql = emit_ddl(design, dialect, schema_name=_SCHEMA, drop=True)
    return sql.encode("utf-8")


def _sink(dialect: str, case: str, path: Path) -> bytes:
    options: dict[str, Any] = {"sql_dialect": dialect}
    if case == "sink-no-drop-no-go":
        SqlSink().write(
            str(path), f"empty{_QUOTED}", [], schema=pa.schema([]), drop=False, go=False, **options
        )
    else:
        table = pa.table(
            {
                "id": pa.array([7], type=pa.uint64()),
                _QUOTED: pa.array(["one"], type=pa.dictionary(pa.int8(), pa.string())),
                "parent_id": pa.array([3], type=pa.uint8()),
                "amount": pa.array([None], type=pa.decimal128(9, 0)),
                "instant": pa.array([0], type=pa.timestamp("ns", tz="UTC")),
                "clock": pa.array([0], type=pa.time32("ms")),
                "ratio": pa.array([1.5], type=pa.float32()),
                "flag": pa.array([True]),
                "contents": pa.array([b"\xaa\x01"]),
            }
        )
        SqlSink().write(
            str(path),
            f"child{_QUOTED}",
            table.to_batches(),
            schema_name=_SCHEMA,
            columns={
                "id": {"identity": {"start": 7, "step": -2}},
                _QUOTED: {"max_length": 32},
                "amount": {"nullable": False},
            },
            primary_key=["id", _QUOTED],
            foreign_keys=[
                {
                    "name": "ref_parent",
                    "columns": ["parent_id", _QUOTED],
                    "ref_table": "parent",
                    "ref_columns": ["id", _QUOTED],
                }
            ],
            table_prefix="gen_",
            unique=[[_QUOTED, "parent_id"], ["flag"]],
            checks=[
                {
                    "name": "ck_amount",
                    "expression": {
                        "op": ">=",
                        "left": {"column": "amount"},
                        "right": {"literal": 0},
                    },
                }
            ],
            defaults={_QUOTED: "O'Reilly\\path\nGO\nlast", "amount": 1, "id": 0},
            **options,
        )
    # The version header is supplied by the sink independently of its DDL.
    return path.read_bytes().split(b"\n", 1)[1]


@pytest.mark.parametrize("dialect", _DIALECTS)
@pytest.mark.parametrize(
    "case",
    ("contract", "design", "design-legacy", "design-no-drop-no-go", "sink", "sink-no-drop-no-go"),
)
def test_ddl_writer_golden(dialect: str, case: str, tmp_path: Path) -> None:
    if case == "contract":
        actual = _contract(dialect)
    elif case.startswith("design"):
        actual = _design(dialect, case)
    else:
        actual = _sink(dialect, case, tmp_path / "script.sql")
    assert actual == (_FIXTURES / f"{case}.{dialect}.sql").read_bytes()
