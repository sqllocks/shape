"""Tiny attributed synthetic fixtures; no downloads or network calls."""

import argparse
import json
from pathlib import Path

import pytest
from shape_claims.cli import ClaimsCommand
from shape_claims.ontology import prepare

pytestmark = [pytest.mark.conformance, pytest.mark.zero_network]
FIXTURES = Path(__file__).parent / "fixtures/ontology"


@pytest.mark.parametrize(
    "source,filename,version",
    [("onet", "onet.tsv", "31.0"), ("esco", "esco.csv", "fixture-version")],
)
def test_local_ontology_fixture(source, filename, version, tmp_path):
    credits = json.loads((FIXTURES / "ATTRIBUTION.json").read_text(encoding="utf-8"))
    first = prepare(FIXTURES / filename, source=source, version=version, seed=42)
    second = prepare(FIXTURES / filename, source=source, version=version, seed=42)
    assert first == second
    assert first["attribution"] == credits[source]
    assert all(row["synthetic"] for row in first["tables"]["occupations"])
    assert (
        "synthetic" in first["source_data"]["modifications"].lower()
        or first["source_data"]["synthetic"]
    )
    path = tmp_path / "prepared.json"
    path.write_text(json.dumps(first))
    out = tmp_path / "items.jsonl"
    parser = argparse.ArgumentParser()
    command = ClaimsCommand()
    command.configure(parser)
    assert (
        command.run(
            parser.parse_args(
                ["generate", str(path), "-o", str(out), "--seed", "42", "--difficulty", "1.03"]
            )
        )
        == 0
    )
    for line in out.read_text(encoding="utf-8").splitlines():
        item = json.loads(line)
        assert item["attribution"] == first["attribution"]
        assert item["topic_group"] == "real_niche"
        assert item["synthetic"] is True
        assert item["difficulty"] == 1.03
        assert item["source_data"]["sha256"] == first["source_data"]["sha256"]


def test_ontology_discovery():
    from shape import engine_capabilities

    assert engine_capabilities(platform="synthetic-claims", operation="ontology_claims")


def test_explicit_download_checksums_with_offline_fixture(tmp_path, monkeypatch):
    import hashlib
    import io
    from types import SimpleNamespace

    import shape_claims.fetch_ontology as fetch

    data = (FIXTURES / "onet.tsv").read_bytes()
    monkeypatch.setattr(
        fetch,
        "build_opener",
        lambda *args: SimpleNamespace(open=lambda *args, **kwargs: io.BytesIO(data)),
    )
    target = tmp_path / "downloaded.tsv"
    with pytest.raises(ValueError, match="checksum"):
        fetch.download(
            source="onet",
            url="https://www.onetcenter.org/fixture.tsv",
            sha256="0" * 64,
            output=target,
        )
    assert not target.exists()
    fetch.download(
        source="onet",
        url="https://www.onetcenter.org/fixture.tsv",
        sha256=hashlib.sha256(data).hexdigest(),
        output=target,
    )
    assert target.read_bytes() == data
    with pytest.raises(ValueError, match="official"):
        fetch.download(
            source="onet",
            url="https://example.invalid/file",
            sha256="0" * 64,
            output=tmp_path / "invalid",
        )
