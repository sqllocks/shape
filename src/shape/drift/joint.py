"""Drift of the joint analysis (#47): a broken dependency, a placeholder surge, a rise in the
share of implausible rows and a shift in an association, each naming the columns and the value.

The input is the ``joint`` entry and the ``placeholders`` of a table profile
(``shape.profile.joint``); a profile without them (an older one, a window of the stream profiler)
has nothing to compare and yields no change here.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from .engine import Policy, TableView, View

MIN_REPORTED_CONFIDENCE = 0.8  # profiles list dependencies at or above this confidence
_ASSOC_KEYS = (
    "cramers_v",
    "theil_u_a_given_b",
    "theil_u_b_given_a",
    "pearson",
    "spearman",
    "correlation_ratio",
)


def _skipped(policy: Policy, scope: str | None, columns: list[str]) -> bool:
    """A change on several columns is dropped when any is ignored, and kept when any is selected."""
    if policy.ignore and any(policy._matches(policy.ignore, scope, c) for c in columns):
        return True
    return bool(policy.only) and not any(policy._matches(policy.only, scope, c) for c in columns)


def _record(
    column: str,
    kind: str,
    baseline: Any,
    current: Any,
    score: float,
    detail: dict[str, Any],
    message: str,
) -> dict[str, Any]:
    from .engine import KIND_SEVERITY

    return {
        "column": column,
        "kind": kind,
        "baseline": baseline,
        "current": current,
        "severity": KIND_SEVERITY[kind],
        "score": round(min(1.0, max(0.0, float(score))), 4),
        "message": message,
        "detail": detail,
    }


def _label(table: str | None, name: str) -> str:
    return f"{table}.{name}" if table else name


def _fd_key(entry: Mapping[str, Any]) -> tuple[tuple[str, ...], str]:
    return tuple(entry["determinant"]), str(entry["dependent"])


def _noise(confidence: float, n_base: int, n_cur: int) -> float:
    """Three standard errors of a confidence measured on two samples: a drop inside it is not
    evidence of a change."""
    p = min(max(confidence, 0.0), 1.0)
    return 3.0 * math.sqrt(max(p * (1.0 - p), 0.0) * (1.0 / max(n_base, 1) + 1.0 / max(n_cur, 1)))


def _placeholder_in(view: View | None, value: str) -> dict[str, Any] | None:
    if view is None:
        return None
    for p in view.placeholders:
        if str(p["value"]) == value:
            return p
    return None


def _dependencies(
    table: str | None,
    bt: TableView,
    ct: TableView,
    scope: str | None,
    policy: Policy,
) -> list[dict[str, Any]]:
    bj, cj = bt.joint or {}, ct.joint or {}
    if not cj.get("dependencies") and not bj.get("dependencies"):
        return []
    n_base, n_cur = int(bj.get("rows_analyzed", 0)), int(cj.get("rows_analyzed", 0))
    base = {_fd_key(e): e for e in bj.get("dependencies", ())}
    cur = {_fd_key(e): e for e in cj.get("dependencies", ())}
    out: list[dict[str, Any]] = []

    def emit(
        dets: tuple[str, ...], dep: str, b_conf: float, basis: str, c: Mapping[str, Any] | None
    ) -> None:
        det = ", ".join(dets)
        subject = det if len(dets) == 1 else f"({det})"
        c_conf = None if c is None else float(c["confidence"])
        effective = c_conf if c_conf is not None else MIN_REPORTED_CONFIDENCE
        drop = b_conf - effective
        limit = max(_th(policy, scope, c)["dependency_confidence"] for c in (*dets, dep))
        floor = max(limit, _noise(b_conf, n_base, n_cur))
        if drop <= floor:
            return
        violations = [] if c is None else list(c.get("violations", ()))
        causes = []
        for v in violations:
            values = v["determinant_value"]
            at = zip(dets, [values] if len(dets) == 1 else values, strict=True)
            ph = next(
                (
                    p
                    for col, val in at
                    if (p := _placeholder_in(ct.columns.get(col), str(val))) is not None
                ),
                None,
            )
            if ph is not None:
                causes.append(
                    {
                        "value": ph["value"],
                        "kind": ph["kind"],
                        "rows": v["rows"],
                        "share_of_rows": ph["share"],
                    }
                )
        detail: dict[str, Any] = {
            "determinant": list(dets),
            "dependent": dep,
            "baseline_confidence": round(b_conf, 6),
            "baseline_basis": basis,
            "current_confidence": None if c_conf is None else round(c_conf, 6),
            "current_confidence_below": MIN_REPORTED_CONFIDENCE if c is None else None,
            "violating_groups": None if c is None else c["violating_groups"],
            "groups": None if c is None else c["groups"],
            "violations": violations,
            "placeholders": causes,
        }
        shown = "<" + format(MIN_REPORTED_CONFIDENCE, ".3f") if c_conf is None else f"{c_conf:.3f}"
        verb = "determines" if len(dets) == 1 else "determine"
        msg = f"{subject} no longer {verb} {dep}: confidence {b_conf:.3f} -> {shown}"
        if c is not None:
            msg += f" ({c['violating_groups']} violating groups"
            if violations:
                v0 = violations[0]
                at_value = (
                    repr(v0["determinant_value"])
                    if len(dets) == 1
                    else "(" + ", ".join(repr(x) for x in v0["determinant_value"]) + ")"
                )
                msg += (
                    f"; worst: {subject}={at_value} maps to "
                    f"{v0['distinct_dependents']} {dep} values"
                )
            msg += ")"
        if causes:
            msg += (
                f"; placeholder {causes[0]['value']!r} in {det} "
                f"({causes[0]['share_of_rows']:.1%} of rows)"
            )
        if basis == "key":
            msg += f" ({det} was unique, so the dependency held trivially)"
        out.append(
            _with_columns(
                [*dets, dep],
                _label(table, f"{det} -> {dep}"),
                "dependency_broken",
                round(b_conf, 6),
                None if c_conf is None else round(c_conf, 6),
                drop,
                detail,
                msg,
            )
        )

    cur_single = {(k[0][0], k[1]) for k in cur if len(k[0]) == 1}
    cur_keys = {tuple(k["fields"]) for k in cj.get("keys", ())}
    for key, b in base.items():
        dets, dep = key[0], key[1]
        if _skipped(policy, scope, [*dets, dep]):
            continue
        if any(c not in ct.columns for c in (*dets, dep)):
            continue  # a removed column is a column change already
        found = cur.get(key)
        if found is None:
            analysed = set(cj.get("columns", ()))
            if len(dets) > 1:
                analysed = set(cj.get("categorical_columns", ()))
            if any(c not in analysed for c in (*dets, dep)):
                continue  # not measured now
            if any(ct.columns[c].unique_like for c in dets):
                continue  # the determinant became a key (holds trivially)
            if len(dets) > 1:
                # a pair is left out of the list when a column alone explains the dependent as well,
                # when the pair became a key, or when the triple budget ran out: none is a break
                if "multi_determinant_pairs_evaluated" not in cj:
                    continue  # a profile made before pairs were analysed
                if cj.get("multi_determinant_capped") or tuple(dets) in cur_keys:
                    continue
                if any((c, dep) in cur_single for c in dets):
                    continue
        emit(dets, dep, float(b["confidence"]), "dependency", found)
    for key, c in cur.items():
        det, dep = key[0][0], key[1]
        if key in base or len(key[0]) != 1 or _skipped(policy, scope, [det, dep]):
            continue
        bv = bt.columns.get(det)
        if bv is None or dep not in bt.columns:
            continue
        if bv.unique_like:  # a unique determinant determined every column, trivially
            emit((det,), dep, 1.0, "key", c)
    return out


def _placeholders(
    table: str | None,
    bt: TableView,
    ct: TableView,
    scope: str | None,
    policy: Policy,
    skipped: list[dict[str, Any]] | None = None,
    *,
    column_pairs: Mapping[str, str] | None = None,
) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for name, cv in ct.columns.items():
        old = name if column_pairs is None else column_pairs.get(name)
        bv = bt.columns.get(old) if old is not None else None
        if bv is None or _skipped(policy, scope, [name]):
            continue
        blind = [
            s for s, v in (("baseline", bv), ("current", cv)) if "placeholders" in v.suppressed
        ]
        if blind:  # a safe capture removed the sentinels on one side: no surge can be judged
            if skipped is not None:
                where = " and ".join(blind)
                skipped.append(
                    {
                        "column": _label(table, name),
                        "kind": "placeholder_surge",
                        "captured_safe": blind,
                        "reason": f"its placeholder values were captured safe (statistics and "
                        f"formats only) on the {where} side; re-profile with --capture full",
                    }
                )
            continue
        if not cv.placeholders:
            continue
        th = _th(policy, scope, name)
        for p in cv.placeholders:
            value = str(p["value"])
            known = _placeholder_in(bv, value)
            if known is not None:
                before = float(known["share"])
            elif bv.top_values and value in bv.top_values:
                before = float(bv.top_values[value]) * (1.0 - (bv.null_rate or 0.0))
            else:
                before = 0.0
            now = float(p["share"])
            if now - before <= th["placeholder_share"]:
                continue
            msg = (
                f"{name}: placeholder {value!r} ({str(p['kind']).replace('_', ' ')}) went from "
                f"{before:.1%} to {now:.1%} of rows"
            )
            record = _with_columns(
                [name],
                _label(table, name),
                "placeholder_surge",
                round(before, 6),
                round(now, 6),
                now - before,
                {
                    "value": value,
                    "placeholder_kind": p["kind"],
                    "baseline_share": round(before, 6),
                    "current_share": round(now, 6),
                    "rows": p["count"],
                    "evidence": p["evidence"],
                },
                msg,
            )
            if old != name:
                record["renamed_from"] = old
            out.append(record)
    return out


def _implausible(
    table: str | None, bt: TableView, ct: TableView, scope: str | None, policy: Policy
) -> list[dict[str, Any]]:
    th = policy.for_column(scope, None)
    b = (bt.joint or {}).get("implausible_rate")
    c = (ct.joint or {}).get("implausible_rate")
    if b is None or c is None or c - b <= th["implausible_rate"]:
        return []
    cj = ct.joint or {}
    # the columns that can make a row implausible: those holding placeholders, and those of a
    # dependency with violations; the change follows the ignore and only lists through them
    involved = sorted(
        {n for n, v in ct.columns.items() if v.placeholders}
        | {
            str(col)
            for e in cj.get("dependencies", ())
            if e.get("violations")
            for col in [*e["determinant"], e["dependent"]]
        }
    )
    if involved and _skipped(policy, scope, involved):
        return []
    msg = f"implausible rows went from {b:.1%} to {c:.1%}"
    return [
        _record(
            _label(table, "(rows)"),
            "implausible_rate_change",
            b,
            c,
            c - b,
            {
                "by_dependency": cj.get("implausible_by_dependency"),
                "by_placeholder": cj.get("implausible_by_placeholder"),
            },
            msg,
        )
    ]


def _associations(
    table: str | None, bt: TableView, ct: TableView, scope: str | None, policy: Policy
) -> list[dict[str, Any]]:
    base = {(e["a"], e["b"], e["kind"]): e for e in (bt.joint or {}).get("associations", ())}
    out: list[dict[str, Any]] = []
    for e in (ct.joint or {}).get("associations", ()):
        b = base.get((e["a"], e["b"], e["kind"]))
        if b is None or _skipped(policy, scope, [e["a"], e["b"]]):
            continue
        shift = max(_th(policy, scope, c)["association_shift"] for c in (e["a"], e["b"]))
        for key in _ASSOC_KEYS:
            if key not in e or b.get(key) is None or e[key] is None:
                continue
            if abs(abs(e[key]) - abs(b[key])) > shift:
                out.append(
                    _with_columns(
                        [e["a"], e["b"]],
                        _label(table, f"{e['a']} ~ {e['b']}"),
                        "association_shift",
                        b[key],
                        e[key],
                        abs(abs(e[key]) - abs(b[key])),
                        {"measure": key, "kind": e["kind"]},
                        f"{e['a']} ~ {e['b']}: {key} {b[key]:.3f} -> {e[key]:.3f}",
                    )
                )
    return out


def _reference_pairs(
    table: str | None, bt: TableView, ct: TableView, scope: str | None, policy: Policy
) -> list[dict[str, Any]]:
    base = {
        (tuple(e["columns"]), e["reference"]): e
        for e in (bt.joint or {}).get("reference_pairs", ())
    }
    out: list[dict[str, Any]] = []
    for e in (ct.joint or {}).get("reference_pairs", ()):
        b = base.get((tuple(e["columns"]), e["reference"]))
        if b is None or b["match_rate"] is None or e["match_rate"] is None:
            continue
        if _skipped(policy, scope, list(e["columns"])):
            continue
        drop = b["match_rate"] - e["match_rate"]
        if drop <= max(_th(policy, scope, c)["reference_match_rate"] for c in e["columns"]):
            continue
        names = ", ".join(e["columns"])
        out.append(
            _with_columns(
                list(e["columns"]),
                _label(table, f"({names}) in {e['reference']}"),
                "reference_match_change",
                b["match_rate"],
                e["match_rate"],
                drop,
                {
                    "columns": e["columns"],
                    "reference": e["reference"],
                    "mismatched": e["mismatched"],
                    "examples": e["examples"],
                },
                f"({names}) in {e['reference']}: {b['match_rate']:.1%} of rows -> "
                f"{e['match_rate']:.1%} hold a real combination",
            )
        )
    return out


def diff_joint(
    table: str | None,
    bt: TableView,
    ct: TableView,
    policy: Policy,
    skipped: list[dict[str, Any]] | None = None,
    *,
    scope: str | None = None,
    column_pairs: Mapping[str, str] | None = None,
) -> list[tuple[str | None, str | None, dict[str, Any]]]:
    """Joint changes between two tables as ``(table, column, record)`` (the engine's shape).
    ``table`` names the records (``None`` for a single table); ``scope`` is the table name the
    policy's patterns are matched against (default ``table``). Each record follows the
    thresholds and ``min_severity`` of its columns (the strictest of them)."""
    from .engine import SEVERITY_RANK
    from .multivariate import diff_multivariate

    scope = table if scope is None else scope
    records = (
        _dependencies(table, bt, ct, scope, policy)
        + _placeholders(table, bt, ct, scope, policy, skipped, column_pairs=column_pairs)
        + _implausible(table, bt, ct, scope, policy)
        + _associations(table, bt, ct, scope, policy)
        + _reference_pairs(table, bt, ct, scope, policy)
        + diff_multivariate(table, bt, ct, policy.for_column(scope, None), policy)
    )
    out: list[tuple[str | None, str | None, dict[str, Any]]] = []
    for r in records:
        columns = r.pop("_columns", None) or [None]
        floor = max(SEVERITY_RANK[_th(policy, scope, c)["min_severity"]] for c in columns)
        if SEVERITY_RANK[r["severity"]] >= floor:
            column = columns[0] if "renamed_from" in r else None
            out.append((table, column, r))
    return out


def _th(policy: Policy, scope: str | None, column: str | None) -> dict[str, Any]:
    return policy.for_column(scope, column)


def _with_columns(columns: list[str], *args: Any) -> dict[str, Any]:
    """A record that also names its columns (for the per-column policy; removed before it is
    returned)."""
    record = _record(*args)
    record["_columns"] = [str(c) for c in columns]
    return record
