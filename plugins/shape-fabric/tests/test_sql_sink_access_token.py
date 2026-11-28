"""Supplied SQL access tokens through the registered SQL Server and Warehouse sinks."""

import logging
import struct
import sys
import traceback
from types import SimpleNamespace

import pytest
from shape_fabric import SqlServerSink, WarehouseSink
from shape_fabric.testing import FakeSqlServer, MemoryFS

from shape.errors import ShapeError

FAKE_TOKEN = "fake-sink-bearer-for-tests"


@pytest.fixture(params=["mssql", "warehouse"])
def target(request):
    if request.param == "mssql":
        return SqlServerSink(), "mssql://db.example.test/appdb", {}
    fs = MemoryFS()
    return (
        WarehouseSink(),
        "warehouse://endpoint.datawarehouse.fabric.microsoft.com/appdb",
        {"staging_path": "onelake://Analytics/Sales/Files", "filesystem": fs},
    )


@pytest.mark.parametrize("reference", [False, True], ids=["literal", "environment"])
def test_sink_writes_with_access_token(target, batches, monkeypatch, caplog, reference):
    sink, uri, options = target
    server = FakeSqlServer(options.get("filesystem"))
    calls = []

    def connect(text, **kwargs):
        calls.append((text, kwargs))
        return server.connect(text)

    monkeypatch.setitem(sys.modules, "pyodbc", SimpleNamespace(connect=connect, Error=RuntimeError))
    monkeypatch.setenv("SHAPE_TEST_SQL_TOKEN", FAKE_TOKEN)
    value = "env://SHAPE_TEST_SQL_TOKEN" if reference else FAKE_TOKEN
    with caplog.at_level(logging.DEBUG):
        assert sink.write(uri, "customer", batches, auth="token", token=value, **options) == 7
    ((text, kwargs),) = calls
    assert len(server.rows("dbo", "customer")) == 7
    assert "Database=appdb" in text and "UID=" not in text and "PWD=" not in text
    assert FAKE_TOKEN not in text and FAKE_TOKEN not in caplog.text
    assert kwargs["autocommit"] is False
    encoded = FAKE_TOKEN.encode("utf-16-le")
    assert kwargs["attrs_before"] == {1256: struct.pack("<I", len(encoded)) + encoded}


def test_sink_masks_invalid_token_in_errors_and_logs(target, batches, monkeypatch, caplog):
    sink, uri, options = target

    def connect(text, **kwargs):
        raise RuntimeError(f"28000: rejected token {FAKE_TOKEN}")

    monkeypatch.setitem(sys.modules, "pyodbc", SimpleNamespace(connect=connect, Error=RuntimeError))
    with caplog.at_level(logging.DEBUG):
        with pytest.raises(ShapeError, match=r"Entra access token.*invalid or expired") as err:
            sink.write(uri, "customer", batches, auth="token", token=FAKE_TOKEN, **options)
    assert FAKE_TOKEN not in str(err.value)
    assert FAKE_TOKEN not in "".join(traceback.format_exception(err.value))
    assert FAKE_TOKEN not in caplog.text


def test_sink_refuses_login_settings_before_ado_normalization(target, batches, monkeypatch):
    sink, uri, options = target

    def connect(text, **kwargs):
        pytest.fail("the driver should not be called with conflicting credentials")

    monkeypatch.setitem(sys.modules, "pyodbc", SimpleNamespace(connect=connect, Error=RuntimeError))
    connection_string = f"Data Source=s;Initial Catalog=db;AccessToken={FAKE_TOKEN}"
    with pytest.raises(ShapeError, match="connection string.*login") as err:
        sink.write(
            uri, "customer", batches, connection_string=connection_string, token="fake", **options
        )
    assert FAKE_TOKEN not in str(err.value)
