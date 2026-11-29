"""Keep the Owner-approved stable bridge surface at the 1.7 baseline."""

from __future__ import annotations

import hashlib
import json
import re
import shutil
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Event
from types import SimpleNamespace
from typing import Any
from uuid import UUID

import pytest
import vectors_lib
from jsonschema_lite import validate

import shape
from shape.artifact.io import read_artifact
from shape.bridge import jobs
from shape.bridge.core import Bridge
from shape.bridge.protocol import dumps
from shape.bridge.registry import COMMANDS
from shape.bridge.schemas import all_schemas, render

DOCS = Path(__file__).resolve().parents[2] / "docs"
SCHEMAS = DOCS / "bridge" / "schema"
VECTORS = DOCS / "bridge" / "vectors"
BASELINE = SCHEMAS / "1.7" / "stable.json"
REPLIES = VECTORS / "1.7" / "stable.json"
STABLE = {"profile", "profile_show", "diff", "check", "job_status", "job_cancel", "job_list"}
JOB_ID = "job-000000000001"
TIMESTAMP = "2026-11-18T00:00:00.000+00:00"


def _read(path: Path) -> Any:
    return json.loads(path.read_bytes())


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _wire(response: dict[str, Any]) -> bytes:
    return (
        json.dumps(response, sort_keys=True, ensure_ascii=True, allow_nan=False) + "\n"
    ).encode()


def _published_cases() -> dict[str, list[dict[str, Any]]]:
    published = {}
    for path in sorted(REPLIES.parent.glob("*.json")):
        if path == REPLIES:
            continue
        cases = [case for case in _read(path)["cases"] if case["request"]["command"] in STABLE]
        if cases:
            published[path.name] = cases
    return published


def test_stable_commands_cannot_be_demoted_removed_or_implicitly_promoted() -> None:
    published = _read(SCHEMAS / "index.json")["commands"]
    expected = {name: "stable" if name in STABLE else "experimental" for name in COMMANDS}
    assert {name for name, level in expected.items() if level == "stable"} == STABLE
    assert {name: command.stability for name, command in COMMANDS.items()} == expected
    assert {name: entry["stability"] for name, entry in published.items()} == expected


def test_baseline_requires_a_documented_revision() -> None:
    guide = (DOCS / "BRIDGE.md").read_text(encoding="utf-8")
    digest = _sha256(BASELINE.read_bytes())
    assert re.search(rf"^Stable bridge baseline SHA-256: `{digest}`$", guide, re.MULTILINE)


def test_stable_schemas_match_the_baseline() -> None:
    pinned = _read(BASELINE)["schemas"]
    required = {
        f"commands/{name}.{kind}.schema.json" for name in STABLE for kind in ("request", "result")
    } | {"job.schema.json"}
    assert set(pinned) == required
    live = all_schemas()
    for path, digest in pinned.items():
        schema = (SCHEMAS / path).read_bytes()
        assert _sha256(schema) == digest, path
        assert render(live[path]).encode() == schema, path


def test_stable_vectors_match_the_baseline() -> None:
    baseline = _read(BASELINE)
    assert _sha256(REPLIES.read_bytes()) == baseline["exact_vectors"]
    assert {
        name: _sha256(_wire({"cases": cases})) for name, cases in _published_cases().items()
    } == baseline["published_vectors"]


def _assert_reply(
    actual: dict[str, Any], expected: dict[str, Any], schemas: dict[str, Any], case: str
) -> None:
    assert (dumps(actual) + "\n").encode() == _wire(expected), case
    assert validate(actual, schemas["response.schema.json"]) == [], case
    if not actual["ok"]:
        return
    command, result = actual["command"], actual["result"]
    if COMMANDS[command].job and "job_id" in result:
        assert validate(result, schemas["job.schema.json"]) == [], case
        return
    assert validate(result, schemas[f"commands/{command}.result.schema.json"]) == [], case
    if command == "job_status" and result["status"] == "succeeded":
        assert (
            validate(result["result"], schemas[f"commands/{result['command']}.result.schema.json"])
            == []
        ), case


def _resolve(value: Any, directory: Path) -> Any:
    def profile_id(match: re.Match[str]) -> str:
        # Profile statistics can produce different artifact bytes across platforms.
        _, parts = read_artifact(directory / match[1], notice=False)
        return _sha256(parts["profile.json"])

    serialized = json.dumps(value).replace("${JOB_ID}", JOB_ID)
    resolved = re.sub(r"\$\{PROFILE_ID:([\w.-]+)\}", profile_id, serialized)
    return vectors_lib.substitute(json.loads(resolved), str(directory))


def test_replay_every_frozen_stable_vector(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    frozen = _read(REPLIES)
    published = _published_cases()
    assert frozen["api_version"] == "1.7"
    assert set(published) == set(frozen["published_replies"])
    suites = {}
    for name, cases in published.items():
        replies = frozen["published_replies"][name]
        assert set(replies) == {case["name"] for case in cases}
        suites[name] = [{**case, "response": replies[case["name"]]} for case in cases]
    suites[REPLIES.name] = frozen["cases"]
    assert {case["request"]["command"] for cases in suites.values() for case in cases} == STABLE

    schemas = all_schemas()
    fixtures = VECTORS / "fixtures"
    for name, cases in suites.items():
        directory = tmp_path / Path(name).stem
        directory.mkdir()
        for source in (
            fixtures / "a.csv",
            fixtures / "contract.json",
            *(fixtures / "diff_renames").glob("*.csv"),
        ):
            shutil.copy(source, directory)
        with monkeypatch.context() as patched:
            patched.setattr(jobs, "now_iso", lambda: TIMESTAMP)
            patched.setattr(jobs, "uuid", SimpleNamespace(uuid4=lambda: UUID(int=1 << 80)))
            _replay(cases, directory, schemas, patched)


def _replay(
    cases: list[dict[str, Any]],
    directory: Path,
    schemas: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    bridge = Bridge(directory / "jobs")
    release = Event()
    release.set()
    profile = shape.profile

    def gated_profile(*args: Any, **kwargs: Any) -> Any:
        assert release.wait(30)
        return profile(*args, **kwargs)

    monkeypatch.setattr(shape, "profile", gated_profile)
    try:
        for case in cases:
            request = _resolve(case["request"], directory)
            assert request["api_version"] == "1.7"
            assert (
                validate(request, schemas[f"commands/{request['command']}.request.schema.json"])
                == []
            ), case["name"]
            if request.get("options", {}).get("async"):
                release.clear()
            if request["command"] == "job_cancel" and not release.is_set():
                with ThreadPoolExecutor(max_workers=1) as executor:
                    cancelling = executor.submit(bridge.handle, request)
                    try:
                        assert bridge.jobs._live[JOB_ID][1].wait(10)
                    finally:
                        release.set()
                    actual = cancelling.result(timeout=30)
            else:
                if request["command"] == "job_status" and not release.is_set():
                    release.set()
                    worker, _ = bridge.jobs._live[JOB_ID]
                    worker.join(30)
                    assert not worker.is_alive()
                actual = bridge.handle(request)
            expected = _resolve(case["response"], directory)
            _assert_reply(actual, expected, schemas, case["name"])
    finally:
        release.set()
        bridge.close()
