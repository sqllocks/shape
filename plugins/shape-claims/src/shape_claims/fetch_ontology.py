"""Experimental explicit ontology download command. Never imported by generation or tests."""

from __future__ import annotations

import hashlib
import os
import re
import tempfile
from pathlib import Path
from urllib.parse import urlparse
from urllib.request import HTTPRedirectHandler, build_opener

_HOSTS = {"onet": {"www.onetcenter.org", "onetcenter.org"}, "esco": {"esco.ec.europa.eu"}}


def download(*, source: str, url: str, sha256: str, output: str | Path) -> None:
    """Explicit HTTPS download with official-host restriction and a required checksum."""
    hosts = _HOSTS.get(source, set())

    def check(address):
        parsed = urlparse(address)
        if parsed.scheme != "https" or parsed.hostname not in hosts or parsed.username:
            raise ValueError("download must use an official source HTTPS URL")

    check(url)
    if not re.fullmatch(r"[0-9a-f]{64}", sha256):
        raise ValueError("download needs the expected lowercase SHA-256")
    target = Path(output)
    if target.exists():
        raise ValueError("download output already exists")

    class Redirect(HTTPRedirectHandler):
        def redirect_request(self, req, fp, code, msg, headers, newurl):
            check(newurl)
            return super().redirect_request(req, fp, code, msg, headers, newurl)

    target.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(dir=target.parent)
    try:
        digest = hashlib.sha256()
        size = 0
        with (
            os.fdopen(fd, "wb") as stream,
            build_opener(Redirect()).open(url, timeout=60) as response,
        ):
            while block := response.read(1024 * 1024):
                size += len(block)
                if size > 256 * 1024 * 1024:
                    raise ValueError("download exceeds 256 MiB")
                digest.update(block)
                stream.write(block)
        if digest.hexdigest() != sha256:
            raise ValueError("download checksum mismatch")
        os.replace(temporary, target)
    finally:
        Path(temporary).unlink(missing_ok=True)
