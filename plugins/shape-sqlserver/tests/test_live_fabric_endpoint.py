"""Needs a Fabric account. Not run in CI."""

import os

import pytest
from shape_sqlserver import SqlServerSource


@pytest.mark.live
def test_fabric_sql_analytics_endpoint_reads_catalog():
    uri = os.environ.get("SHAPE_LIVE_FABRIC_SQL_ENDPOINT_URI")
    if not uri:
        pytest.fail("Set SHAPE_LIVE_FABRIC_SQL_ENDPOINT_URI to a Fabric table URI")
    schema = SqlServerSource().schema(uri, auth="token", token="env://SHAPE_LIVE_FABRIC_SQL_TOKEN")
    assert len(schema) > 0
