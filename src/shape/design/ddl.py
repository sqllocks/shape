"""DDL for a designed schema, using the same renderer and dialects as the SQL sink.

``CREATE TABLE`` statements first, then one ``ALTER TABLE ... ADD CONSTRAINT ... FOREIGN KEY``
per foreign key, so table order never matters. On Fabric Warehouse, which does not enforce
constraints, foreign keys are declared ``NOT ENFORCED``. The text depends on the design and the
options only: no timestamp, no version, so the same design gives the same bytes.
"""

from __future__ import annotations

import pyarrow as pa  # type: ignore[import-untyped]

from shape.design.model import DesignError
from shape.design.result import SchemaDesign, Table
from shape.generation._ddl import (
    DIALECTS as DIALECTS,
)
from shape.generation._ddl import (
    FABRIC_WAREHOUSE,
    alter_table_add,
    base_dialect,
    foreign_key_constraint,
    qualified_name,
    render_table,
    script_comment,
)
from shape.generation._ddl import quote_identifier as _quote


def emit_ddl(
    design: SchemaDesign,
    dialect: str = "tsql",
    *,
    schema_name: str | None = None,
    drop: bool = False,
    go: bool = True,
) -> str:
    """The DDL script for ``design``. ``drop`` adds a ``DROP TABLE`` before each ``CREATE``;
    ``go`` writes ``GO`` batch separators for T-SQL."""
    return _emit_ddl(design, dialect, schema_name=schema_name, drop=drop, go=go)


def _emit_ddl(
    design: SchemaDesign,
    dialect: str = "tsql",
    *,
    schema_name: str | None = None,
    drop: bool = False,
    go: bool = True,
    _legacy_design_types: bool = False,
) -> str:
    if dialect not in DIALECTS:
        raise DesignError(f"unknown SQL dialect {dialect!r}; choose one of {', '.join(DIALECTS)}")
    fabric = dialect == FABRIC_WAREHOUSE
    use_go = go and base_dialect(dialect) == "tsql"

    def q(name: str) -> str:
        return _quote(name, dialect)

    def qualified(table: str) -> str:
        return qualified_name(table, schema_name, dialect)

    parts = [f"-- Schema design '{script_comment(design.name)}' ({design.mode})"]
    for t in design.tables:
        parts.append(
            f"-- {script_comment(t.kind)}: {script_comment(t.name)}\n"
            + _create(t, qualified(t.name), dialect, drop, use_go, _legacy_design_types)
        )
    foreign: list[str] = []
    for t in design.tables:
        for fk in t.foreign_keys:
            name = f"FK_{t.name}_{'_'.join(fk.columns)}"
            target = qualified(t.name)
            clause = foreign_key_constraint(
                q(name),
                ", ".join(q(c) for c in fk.columns),
                qualified(fk.ref_table),
                ", ".join(q(c) for c in fk.ref_columns),
                fabric=fabric,
            )
            foreign.append(alter_table_add(target, clause, use_go=use_go))
    if foreign:
        parts.append("-- foreign keys\n" + "\n".join(foreign))
    return "\n\n".join(parts) + "\n"


def _create(
    table: Table,
    qualified: str,
    dialect: str,
    drop: bool,
    use_go: bool,
    legacy_design_types: bool,
) -> str:
    schema = pa.schema([pa.field(c.name, pa.string()) for c in table.columns])
    meta = {
        c.name: {
            k: v
            for k, v in (
                ("type", c.type),
                ("nullable", c.nullable),
                ("max_length", c.max_length),
                ("precision", c.precision),
                ("scale", c.scale),
            )
            if v is not None
        }
        for c in table.columns
    }
    # Design dimensions are optional. Resolve only omitted decimal metadata at
    # this boundary; the shared DDL renderer must still validate every explicit
    # value and remain strict for non-design callers.
    for column in table.columns:
        if column.type == "decimal":
            meta[column.name].setdefault("precision", 18)
            meta[column.name].setdefault("scale", 2)
    try:
        return render_table(
            table.name,
            qualified,
            schema,
            meta,
            list(table.primary_key),
            dialect,
            drop=drop,
            use_go=use_go,
            legacy_design_types=legacy_design_types,
        )
    except ValueError as exc:
        raise DesignError(str(exc)) from exc
