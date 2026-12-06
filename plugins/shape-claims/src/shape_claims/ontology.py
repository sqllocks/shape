"""Experimental local ontology import. No download occurs here or at import time."""

from __future__ import annotations

import csv
import hashlib
import random
from pathlib import Path

from shape_claims.render import digest


def attribution(source: str, version: str) -> str:
    """Required source credit and explicit synthetic modification notice."""
    if not version.strip():
        raise ValueError("source version is required")
    if source == "onet":
        return (
            f"This product includes information from the O*NET {version} Database by the "
            "U.S. Department of Labor, Employment and Training Administration (USDOL/ETA). "
            "Used under the CC BY 4.0 license (https://creativecommons.org/licenses/by/4.0/). "
            "O*NET® is a trademark of USDOL/ETA. Shape has modified all or some of this "
            "information by adding synthetic values. USDOL/ETA has not approved, endorsed, "
            "or tested these modifications. Source: https://www.onetcenter.org/database.html"
        )
    if source == "esco":
        return (
            f"ESCO, version {version}. © European Union, 1995-2026. "
            "Source: https://esco.ec.europa.eu/. Reuse with attribution under the European "
            "Commission reuse policy: https://commission.europa.eu/legal-notice_en. "
            "Shape adds synthetic numeric values; these are not official vocational facts."
        )
    raise ValueError("source must be onet or esco")


def prepare(path: str | Path, *, source: str, version: str, seed: int):
    """Create synthetic fact input from a locally extracted occupation-label table.

    Reads O*NET Occupation Data.txt (tab-delimited) or ESCO occupations CSV.
    Occupation identifiers/titles retain source meaning; numeric facts are synthetic.
    Raw datasets are never copied into the package or generated claim set.
    """
    credit = attribution(source, version)
    if isinstance(seed, bool) or not isinstance(seed, int) or seed < 0:
        raise ValueError("seed must be a nonnegative integer")
    data = Path(path).read_bytes()
    import io

    reader = csv.DictReader(
        io.StringIO(data.decode("utf-8-sig")), delimiter="\t" if source == "onet" else ","
    )
    id_column, title_column = (
        ("O*NET-SOC Code", "Title") if source == "onet" else ("conceptUri", "preferredLabel")
    )
    if not reader.fieldnames or not {id_column, title_column} <= set(reader.fieldnames):
        raise ValueError("source table is missing occupation identifier or title columns")
    rows = []
    seen = set()
    for row in reader:
        key, title = row[id_column], row[title_column]
        if not key or not title or key in seen:
            raise ValueError("occupation identifiers and titles must be nonempty and unique")
        seen.add(key)
        rng = random.Random(int(digest([source, version, seed, key]), 16))
        rows.append(
            {
                "id": key,
                "subject": title,
                "training_hours": float(rng.randrange(1, 53) * 40),
                "synthetic": True,
                "source_ontology": source,
            }
        )
    if not rows:
        raise ValueError("source table contains no occupations")
    return {
        "format": "shape-claim-input",
        "version": 1,
        "tables": {"occupations": sorted(rows, key=lambda row: row["id"])},
        "subject_column": "subject",
        "topic_group": "real_niche",
        "keys": {"occupations": "id"},
        "corruptions": [
            {
                "kind": "unit_or_magnitude",
                "table": "occupations",
                "column": "training_hours",
                "difficulty": 2,
            }
        ],
        "source_data": {
            "source": source,
            "version": version,
            "sha256": hashlib.sha256(data).hexdigest(),
            "synthetic": True,
            "modifications": "Occupation identifiers and titles retained; numeric facts invented.",
        },
        "attribution": credit,
    }
