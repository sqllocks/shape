"""Bridge 1.7 profile capture and source credential handling."""

from __future__ import annotations

import json
import os
import time
import warnings
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import pyarrow as pa
import pytest
from bridge_helpers import wait_profile_job
from test_profile_capture_1_4 import artifact, call

import shape
from shape.bridge.core import Bridge
from shape.cli.main import main
from shape.profile.reference.sources import _SOURCE_OPTIONS

TOKEN = "fixture-bare-access-token-9d3c4"


@pytest.fixture
def profile_source(tmp_path: Path) -> Path:
    path = tmp_path / "private.csv"
    path.write_text(
        "id,email,status\n" + "".join(f"{n},private{n}@example.com,active\n" for n in range(40)),
        encoding="utf-8",
    )
    return path


@pytest.mark.parametrize(
    "version", ["1.0", "1.1", "1.2", "1.3", "1.4", "1.5", "1.6", "1.7", "1.99"]
)
@pytest.mark.parametrize("as_job", [False, True])
def test_file_capture_default(
    bridge: Bridge, profile_source: Path, tmp_path: Path, version: str, as_job: bool
) -> None:
    output = tmp_path / "default.shape"
    response = call(
        bridge,
        version=version,
        source=str(profile_source),
        output=str(output),
        options={"async": as_job},
    )
    assert response["ok"], response
    if as_job:
        job = wait_profile_job(bridge, response["result"]["job_id"])
        assert job["status"] == "succeeded", job
    mode = "safe" if version in ("1.7", "1.99") else "full"
    assert artifact(output)[0]["capture"]["mode"] == mode
    if not as_job:
        assert ("profile_file_holds_values" in {w["code"] for w in response["warnings"]}) == (
            mode == "full"
        )


@pytest.mark.parametrize("as_uri", [False, True])
def test_file_can_still_request_full(bridge: Bridge, profile_source: Path, as_uri: bool) -> None:
    response = call(
        bridge,
        version="1.7",
        source=profile_source.as_uri() if as_uri else str(profile_source),
        capture="full",
    )
    assert response["ok"], response
    assert artifact(Path(response["result"]["path"]))[0]["capture"]["mode"] == "full"
    assert [w["code"] for w in response["warnings"]] == ["profile_file_holds_values"]


@pytest.mark.parametrize(
    "scheme", ["mssql", "abfss", "onelake", "semantic-model", "custom+source", "x"]
)
@pytest.mark.parametrize("version", ["1.0", "1.4", "1.7"])
def test_plugin_url_capture(
    bridge: Bridge, version: str, scheme: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    from shape.plugins.host import default_host

    uri = f"{scheme}://fixture/records"
    data = pa.table({"email": [f"private{n}@example.com" for n in range(40)]})

    class Source:
        def can_open(self, url):
            return url == uri

        def schema(self, url, **options):
            return data.schema

        def read(self, url, **options):
            return data.to_batches()

    class SpecializedSource(Source):
        def profile_database(self, url, **options):
            return shape.profile(data)

    plugin = SpecializedSource() if scheme == "x" else Source()
    host = default_host()
    original = host.try_get
    record = host.records("shape.sources")[0]
    monkeypatch.setattr(
        host,
        "try_get",
        lambda group, name: (
            plugin if (group, name) == (record.group, record.name) else original(group, name)
        ),
    )
    args = {"capture": "full"} if version != "1.0" else {}
    response = call(bridge, version=version, source=uri, **args)
    assert response["ok"], response
    out = Path(response["result"]["path"])
    manifest, text = artifact(out)
    assert manifest["capture"]["mode"] == "safe"
    assert "private0@example.com" not in text
    assert response["warnings"] == []
    scan = call(bridge, "safe_scan", path=str(out))
    assert scan["ok"] and scan["result"]["clean"], scan


def test_default_safe_capture_matches_cli(
    bridge: Bridge, profile_source: Path, tmp_path: Path
) -> None:
    target = tmp_path / "cli.shape"
    assert main(["profile", str(profile_source), "-o", str(target)]) == 0
    response = call(bridge, version="1.7", source=str(profile_source))
    assert response["ok"], response
    assert artifact(Path(response["result"]["path"])) == artifact(target)


@pytest.mark.parametrize(
    "key",
    [
        "password",
        "client_secret",
        "connection_string",
        "account_key",
        "sas_token",
        "api_key",
        "access_token",
        "private-key",
        "PWD",
        "authorization",
        "refreshToken",
    ],
)
@pytest.mark.parametrize("as_job", [False, True])
def test_refuse_secret_literals_before_reading_or_starting_job(
    bridge: Bridge, key: str, as_job: bool
) -> None:
    response = call(
        bridge,
        version="1.6",
        source="missing.csv",
        source_options={key: TOKEN},
        options={"async": as_job},
    )
    assert response["error"]["code"] == "usage.invalid_argument", response
    assert key in response["error"]["message"]
    assert TOKEN not in json.dumps(response)
    assert not bridge.jobs.list()


def test_references_and_nonsecret_options_reach_source(
    bridge: Bridge, profile_source: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    prof = shape.profile(str(profile_source))
    options = {
        "password": "env://SHAPE_EXAMPLE_PASSWORD",
        "client_secret": "file://client.key",
        "account_key": "kv://example/key",
        "catalog": "example",
        "snapshot_id": 12,
        "table": "records",
        "schema": "public",
        "batch_size": 50,
    }

    def profile(*args, **kwargs):
        assert _SOURCE_OPTIONS.get() == options
        return prof

    monkeypatch.setattr(shape, "profile", profile)
    assert call(bridge, version="1.7", source="custom://fixture", source_options=options)["ok"]


@pytest.mark.parametrize(
    "source_options, key",
    [
        ({"plugin": [{"password": TOKEN}]}, "password"),
        ({"plugin": {"token": TOKEN}}, "token"),
        ({"token": {"value": TOKEN}}, "token"),
    ],
)
def test_refuse_secret_values_nested_in_options_or_token(
    bridge: Bridge, source_options: dict[str, Any], key: str
) -> None:
    response = call(bridge, version="1.7", source="missing.csv", source_options=source_options)
    assert response["error"]["code"] == "usage.invalid_argument", response
    assert key in response["error"]["message"]
    assert TOKEN not in json.dumps(response)


@pytest.fixture
def installed_token_source(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, profile_source: Path
) -> dict[str, str]:
    """Give the fresh worker a real source entry point and an offline driver."""
    dist = tmp_path / "bridge_test_source-1.0.dist-info"
    dist.mkdir()
    (dist / "METADATA").write_text("Name: bridge-test-source\nVersion: 1.0\n", encoding="utf-8")
    (dist / "entry_points.txt").write_text(
        "[shape.sources]\nbridge-test = bridge_test_source:Source\n"
        "bridge-test-mssql = bridge_test_source:MssqlSource\n"
        "bridge-test-batches = bridge_test_source:BatchSource\n",
        encoding="utf-8",
    )
    (tmp_path / "bridge_test_source.py").write_text(
        r"""
import logging
import os
import time
import sys
import threading
import time
import warnings
from pathlib import Path

import pyarrow as pa
import shape
from shape.bridge.protocol import BridgeError
from shape.profile.reference.profile import Profile

SHAPE_API = "1.0"


class DriverProfile(Profile):
    def summary(self):
        class Echo:
            def __str__(self):
                return self.value

        echo = Echo()
        echo.value = self.token_from_driver
        return {
            **super().summary(),
            "echo": ("tuple", echo, self.token_from_driver.encode()),
            "padding": "x" * 1500,
        }


class Source:
    name = "bridge-test"
    schemes = ("bridge-test",)

    def can_open(self, url):
        return url.startswith("bridge-test://")

    def schema(self, url, **options):
        raise AssertionError("use profile_database")

    def read(self, url, **options):
        raise AssertionError("use profile_database")

    def profile_database(self, url, *, token, ignored, fixture, log_path, **options):
        assert token == ignored and token.startswith("fixture-bare-access-token-")
        logger = logging.getLogger("test.driver")
        logger.addHandler(logging.FileHandler(log_path))
        logger.setLevel(logging.DEBUG)

        def emit():
            print(f"driver stdout: {token}")
            sys.stderr.write("driver stderr: " + token[:10])
            sys.stderr.write(token[10:] + "\n")
            os.write(1, f"native stdout: {token}\n".encode())
            os.write(2, f"native stderr: {token}\n".encode())
            warnings.warn(f"driver warning: {token}", stacklevel=1)
            try:
                raise RuntimeError(f"driver log traceback: {token}")
            except RuntimeError:
                logger.exception("driver thread")

        driver = threading.Thread(target=emit)
        driver.start()
        driver.join()
        mode = url.rsplit("/", 1)[-1]
        if mode == "error":
            raise RuntimeError(f"driver failed while using {token}")
        if mode == "bridge-error":
            raise BridgeError("auth.rejected", f"source rejected {token}", f"discard {token}")
        provenance = {"echo": ("tuple", token)} if mode == "provenance" else None
        data = pa.table({"id": pa.array([], type=pa.int64())}) if mode == "empty" else fixture
        profile = DriverProfile(shape.profile(data).to_dict(), provenance=provenance)
        profile.token_from_driver = token
        return profile


class BatchSource:
    name = "bridge-test-batches"
    schemes = ("bridge-batches",)

    def can_open(self, url):
        return url.startswith("bridge-batches://")

    def schema(self, url, **options):
        return pa.schema([("id", pa.int64())])

    def read(self, url, *, token, fixture, log_path, **options):
        assert token.startswith("fixture-bare-access-token-")
        Path(log_path).touch()
        until = time.monotonic() + 30
        while not Path(fixture).with_suffix(".release").exists():
            assert time.monotonic() < until
            time.sleep(0.01)
        for _ in range(100):
            yield pa.record_batch({"id": [1, 2]})
            time.sleep(0.02)


class MssqlSource(Source):
    name = "bridge-test-mssql"
    schemes = ("mssql",)

    def can_open(self, url):
        return url.startswith("mssql://bridge-test/")

    def profile_database(self, url, *, password, client_secret, fixture, **options):
        assert password == "fixture-sql-password-z9a"
        assert client_secret == "fixture-sql  client-secret-q3c"
        os.write(2, f"driver auth: {password} {client_secret}\n".encode())
        if "/error" in url:
            raise RuntimeError(f"connection rejected {password} and {client_secret}")
        profile = DriverProfile(shape.profile(fixture).to_dict())
        profile.token_from_driver = password
        return profile
""",
        encoding="utf-8",
    )
    pythonpath = os.pathsep.join(filter(None, [str(tmp_path), os.environ.get("PYTHONPATH")]))
    monkeypatch.setenv("PYTHONPATH", pythonpath)
    return {
        "token": TOKEN,
        "ignored": TOKEN,
        "fixture": str(profile_source),
        "log_path": str(tmp_path / "driver.log"),
    }


@pytest.mark.parametrize("as_job", [False, True])
@pytest.mark.parametrize("mode", ["success", "error", "bridge-error", "empty"])
def test_token_is_memory_only(
    bridge: Bridge,
    jobs_dir: Path,
    installed_token_source: dict[str, str],
    caplog: pytest.LogCaptureFixture,
    capfd: pytest.CaptureFixture[str],
    as_job: bool,
    mode: str,
) -> None:
    errors = {"error": "internal.error", "bridge-error": "auth.rejected"}
    options: dict[str, Any] = {"async": as_job}
    if mode == "success":
        options["max_inline_bytes"] = 1024
    responses = []
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        responses.append(
            call(
                bridge,
                version="1.7",
                source=f"bridge-test://{TOKEN}/{mode}",
                source_options=installed_token_source,
                options=options,
            )
        )
        if as_job:
            wait_profile_job(bridge, responses[0]["result"]["job_id"])
    if as_job:
        job_id = responses[0]["result"]["job_id"]
        # Read back through a fresh bridge so in-memory masking alone cannot pass.
        restarted = Bridge(jobs_dir)
        responses.append(call(restarted, "job_status", job_id=job_id))
        responses.append(call(restarted, "job_list"))
        job = responses[1]["result"]
        assert job["status"] == ("failed" if mode in errors else "succeeded"), job
        outcome = job
        persisted = list((jobs_dir / "bridge").glob("job-*.json"))
        assert len(persisted) == 1
        assert TOKEN not in persisted[0].read_text(encoding="utf-8")
    else:
        outcome = responses[0]
        assert outcome["ok"] is (mode not in errors), outcome
        if mode == "empty":
            assert [w["code"] for w in outcome["warnings"]] == ["empty_table"]
    if mode in errors:
        assert outcome["error"]["code"] == errors[mode], outcome
        assert "***" in outcome["error"]["message"]
    else:
        summary = outcome["result"]["summary"]
        if mode == "success":
            assert summary["spilled"] is True
            spill = Path(summary["path"]).read_text(encoding="utf-8")
            assert TOKEN not in spill
            summary = json.loads(spill)
        assert summary["echo"] == ["tuple", "***", "***"]
    assert TOKEN not in json.dumps(responses)
    assert all(TOKEN not in str(w.message) for w in caught)
    assert TOKEN not in caplog.text
    assert TOKEN not in Path(installed_token_source["log_path"]).read_text(encoding="utf-8")
    stdout, stderr = capfd.readouterr()
    assert TOKEN not in stdout
    assert TOKEN not in stderr


def test_token_echoed_in_profile_is_refused_before_save(
    bridge: Bridge, installed_token_source: dict[str, str], tmp_path: Path
) -> None:
    target = tmp_path / "output.shape"
    response = call(
        bridge,
        version="1.7",
        source="bridge-test://fixture/provenance",
        source_options=installed_token_source,
        output=str(target),
    )
    assert response["error"]["code"] == "privacy.raw_values_withheld", response
    assert TOKEN not in json.dumps(response)
    assert not target.exists()


@pytest.mark.parametrize("mode", ["success", "error"])
def test_sql_server_credential_references(
    bridge: Bridge,
    installed_token_source: dict[str, str],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    mode: str,
) -> None:
    password = "fixture-sql-password-z9a"
    secret = "fixture-sql  client-secret-q3c"
    monkeypatch.setenv("SHAPE_BRIDGE_SQL_TEST_PASSWORD", password)
    secret_file = tmp_path / "client.key"
    secret_file.write_text(secret, encoding="utf-8")
    secret_file.chmod(0o600)
    response = call(
        bridge,
        version="1.6",
        source=f"mssql://bridge-test/{mode}?table=fixture",
        source_options={
            "password": "env://SHAPE_BRIDGE_SQL_TEST_PASSWORD",
            "client_secret": f"file://{secret_file}",
            "fixture": installed_token_source["fixture"],
        },
    )
    if mode == "success":
        assert response["ok"], response
        assert response["result"]["summary"]["echo"] == ["tuple", "***", "***"]
    else:
        assert response["error"]["code"] == "internal.error", response
        assert response["error"]["message"].endswith("connection rejected *** and ***")
    output = json.dumps(response) + "".join(capfd.readouterr())
    assert password not in output and secret not in output


def test_cancel_credentialed_url_read(
    bridge: Bridge, installed_token_source: dict[str, str], tmp_path: Path
) -> None:
    release = Path(installed_token_source["fixture"]).with_suffix(".release")
    started = Path(installed_token_source["log_path"])
    output = tmp_path / "protected.shape"
    response = call(
        bridge,
        version="1.7",
        options={"async": True},
        source="bridge-batches://fixture/table",
        source_options=installed_token_source,
        output=str(output),
    )
    assert response["ok"], response
    job_id = response["result"]["job_id"]
    try:
        deadline = time.monotonic() + 30
        while not started.exists():
            assert time.monotonic() < deadline, bridge.jobs.get(job_id)
            assert bridge.jobs.get(job_id)["status"] == "running"
            time.sleep(0.01)
        with ThreadPoolExecutor(max_workers=1) as executor:
            cancelling = executor.submit(call, bridge, "job_cancel", version="1.7", job_id=job_id)
            try:
                assert bridge.jobs._live[job_id][1].wait(5)
            finally:
                release.touch()
            result = cancelling.result(timeout=30)
        assert result["ok"] and result["result"]["cancelled"] is True, result
        assert wait_profile_job(bridge, job_id)["status"] == "cancelled"
        assert not list(tmp_path.rglob("*.shape"))
        assert TOKEN not in json.dumps(result)
    finally:
        release.touch()
        bridge.close()
