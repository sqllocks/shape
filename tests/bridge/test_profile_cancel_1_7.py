"""Cancellation at the bridge's exact profile boundaries."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from threading import Event, Lock
from types import SimpleNamespace

import pyarrow as pa
import pytest
from bridge_helpers import wait_profile_job, write_csv
from test_profile_capture_1_4 import call

import shape
from shape.kernel import dispatch
from shape.plugins import host
from shape.profile.reference import table

URL = "test-profile://fixture/table"


@pytest.fixture(params=["python", "rust"])
def kernel(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch):
    with monkeypatch.context() as scoped:
        scoped.setenv("SHAPE_KERNEL", request.param)
        dispatch.reset()
        try:
            assert dispatch.kernel_name() == request.param
            yield request.param
        finally:
            dispatch.reset()


def install_source(monkeypatch: pytest.MonkeyPatch, read) -> None:
    source = SimpleNamespace(
        can_open=lambda url: url == URL, schema=lambda url: batch().schema, read=read
    )
    record = SimpleNamespace(group="shape.sources", name="test-profile")
    monkeypatch.setattr(
        host,
        "default_host",
        lambda: SimpleNamespace(records=lambda group: [record], try_get=lambda *args: source),
    )


def batch():
    return pa.record_batch({"account": [1, 2], "amount": [10, 30]})


@pytest.mark.parametrize("stage", ["read", "column", "threaded", "table", "save"])
@pytest.mark.parametrize("explicit_output", [False, True])
def test_cancel_profile(bridge, tmp_path, monkeypatch, kernel, stage, explicit_output):
    entered = Event()
    release = Event()
    seen = []

    def pause():
        entered.set()
        assert release.wait(30)

    def read(url):
        try:
            pause()
            yield batch()
            seen.append("next batch")
            yield batch()
        finally:
            seen.append("closed")

    source = URL
    if stage == "read":
        install_source(monkeypatch, read)
    elif stage == "table":
        folder = tmp_path / "dataset"
        folder.mkdir()
        (folder / "a.csv").write_text("first\n1\n2\n", encoding="utf-8")
        (folder / "b.csv").write_text("second\n3\n4\n", encoding="utf-8")
        source = str(folder)
    else:
        source = str(write_csv(tmp_path / "table.csv", rows=40))
    if stage in ("column", "threaded", "table"):
        workers = 2 if stage == "threaded" else 1
        monkeypatch.setenv("PROFILE_POOL", "process")
        monkeypatch.setattr(table, "_n_threads", lambda threads: workers)
        lock = Lock()
        real_profile = table._profile_column

        def profile_column(column, *args, **kwargs):
            value = real_profile(column, *args, **kwargs)
            with lock:
                seen.append(column.name)
                if len(seen) == workers:
                    entered.set()
            assert release.wait(30)
            return value

        monkeypatch.setattr(table, "_profile_column", profile_column)
    if stage == "save":
        real_save = shape.save

        def save(*args, **kwargs):
            value = real_save(*args, **kwargs)
            pause()
            return value

        monkeypatch.setattr(shape, "save", save)

    output = {"output": str(tmp_path / "requested.shape")} if explicit_output else {}
    try:
        response = call(
            bridge,
            version="1.7",
            options={"async": True},
            source=source,
            dataset=stage == "table",
            **output,
        )
        assert response["ok"], response
        job = response["result"]
        assert job["cancellable"] is True
        assert entered.wait(30), wait_profile_job(bridge, job["job_id"])
        with ThreadPoolExecutor(max_workers=1) as executor:
            cancelling = executor.submit(
                call, bridge, "job_cancel", version="1.7", job_id=job["job_id"]
            )
            try:
                assert bridge.jobs._live[job["job_id"]][1].wait(5)
            finally:
                release.set()
            result = cancelling.result(timeout=30)
        assert result["ok"] and result["result"]["cancelled"] is True, result
        final = wait_profile_job(bridge, job["job_id"])
        assert final["status"] == "cancelled" and final["result"] is None and final["error"] is None
        assert not list(tmp_path.rglob("*.shape"))
        if stage == "read":
            assert seen == ["closed"]
        if stage == "column":
            assert seen == ["id"]
        if stage == "table":
            assert seen == ["first"]
        if stage == "threaded":
            assert len(seen) == 2
    finally:
        release.set()


@pytest.mark.parametrize("version", ["1.0", "1.1", "1.2", "1.3", "1.4", "1.5", "1.6", "1.8", None])
def test_other_versions_keep_profile_jobs_uncancellable(bridge, tmp_path, monkeypatch, version):
    release = Event()
    original = shape.profile

    def profile(*args, **kwargs):
        assert release.wait(30)
        return original(*args, **kwargs)

    monkeypatch.setattr(shape, "profile", profile)
    source = str(write_csv(tmp_path / "fixture.csv", rows=40))
    try:
        response = call(bridge, version=version, options={"async": True}, source=source)
        assert response["ok"], response
        job = response["result"]
        assert job["cancellable"] is False
        result = call(bridge, "job_cancel", version="1.7", job_id=job["job_id"])
        assert result["error"]["code"] == "input.job_state"
    finally:
        release.set()
    assert wait_profile_job(bridge, job["job_id"])["status"] == "succeeded"


@pytest.mark.parametrize("kind", ["csv", "dataset", "url"])
def test_completed_artifact_matches_synchronous_profile(
    bridge, tmp_path, monkeypatch, kernel, kind
):
    if kind == "url":
        install_source(monkeypatch, lambda url: iter([batch(), batch()]))
        args = {"source": URL}
    elif kind == "dataset":
        folder = tmp_path / "dataset"
        folder.mkdir()
        write_csv(folder / "a.csv", rows=40)
        write_csv(folder / "b.csv", rows=50)
        args = {"source": str(folder), "dataset": True, "capture": "full"}
    else:
        args = {"source": str(write_csv(tmp_path / "fixture.csv", rows=40))}
    baseline = tmp_path / "baseline.shape"
    output = tmp_path / "async.shape"
    response = call(bridge, version="1.7", output=str(baseline), **args)
    assert response["ok"], response
    response = call(bridge, version="1.7", options={"async": True}, output=str(output), **args)
    assert response["ok"], response
    final = wait_profile_job(bridge, response["result"]["job_id"])
    assert final["status"] == "succeeded", final
    assert output.read_bytes() == baseline.read_bytes()
