"""Run credentialed profiles with driver diagnostics isolated from the bridge."""

from __future__ import annotations

import json
import logging
import os
import subprocess
import sys
from pathlib import Path
from typing import Any, cast

from shape.bridge.context import Context
from shape.bridge.credentials import protected_json, source_token, sql_server_references
from shape.bridge.errors import to_bridge_error
from shape.bridge.jobs import Jobs, JobStore
from shape.bridge.protocol import BridgeError, dumps
from shape.security.credrefs import resolve_reference


def run_protected_profile(args: dict[str, Any], ctx: Context) -> dict[str, Any]:
    # Keep credentials off the command line, out of the environment, and out of files.
    # A driver can write native diagnostics or log from threads outside the caller's context.
    payload = {"args": args, "minor": ctx.minor, "options": ctx.options, "jobs": str(ctx.jobs_dir)}
    worker = subprocess.run(
        [sys.executable, "-m", "shape.bridge.profile_worker"],
        input=dumps(payload).encode("ascii"),
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        check=False,
    )
    if worker.returncode != 0:
        raise BridgeError("internal.error", "the credentialed profile worker ended unexpectedly")
    try:
        response = json.loads(worker.stdout)
    except (ValueError, RecursionError):
        # A broken worker reply can contain diagnostics. Never quote it.
        raise BridgeError(
            "internal.error", "invalid reply from the credentialed profile worker"
        ) from None
    ctx.warnings.extend(response["warnings"])
    if "error" in response:
        error = response["error"]
        raise BridgeError(error["code"], error["message"], error["hint"])
    return cast(dict[str, Any], response["result"])


def _run() -> None:
    # Retain a private reply pipe. Route the worker's stdout to the same null sink as stderr
    # before loading any source, including prints, native driver output and child processes.
    reply = os.dup(1)
    with os.fdopen(reply, "wb") as pipe:
        with open(os.devnull, "wb") as null:
            os.dup2(null.fileno(), 1)
        logging.disable(sys.maxsize)
        from shape.bridge.handlers.flow import profile_source

        payload = json.load(sys.stdin.buffer)
        args = payload["args"]
        secrets = [source_token(args)]
        ctx = Context(
            Jobs(JobStore(Path(payload["jobs"]))),
            minor=payload["minor"],
            options=payload["options"],
        )
        response: dict[str, Any] = {}
        try:
            options = dict(args.get("source_options", {}))
            for key, reference in sql_server_references(args).items():
                value = resolve_reference(reference)
                secrets.append(value)
                options[key] = value
            args["source_options"] = options
            response["result"] = profile_source(args, ctx, secrets=tuple(filter(None, secrets)))
        except Exception as exc:
            response["error"] = to_bridge_error(exc, *secrets).to_dict()
        response["warnings"] = ctx.warnings
        pipe.write(dumps(protected_json(response, *secrets)).encode("ascii"))


if __name__ == "__main__":
    _run()
