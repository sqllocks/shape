"""Run credentialed profiles with driver diagnostics isolated from the bridge."""

from __future__ import annotations

import json
import logging
import os
import subprocess
import sys
import tempfile
from collections.abc import Callable
from pathlib import Path
from typing import Any, cast

from shape.bridge.context import Context
from shape.bridge.credentials import protected_json, source_token, sql_server_references
from shape.bridge.errors import to_bridge_error
from shape.bridge.jobs import JobCancelled, Jobs, JobStore
from shape.bridge.protocol import BridgeError, dumps
from shape.profile.cancellation import ProfileCancelled
from shape.security.credrefs import resolve_reference


def run_protected_profile(
    args: dict[str, Any], ctx: Context, *, requested: Callable[[], bool] | None = None
) -> dict[str, Any]:
    # Keep credentials off the command line, out of the environment, and out of files.
    # A driver can write native diagnostics or log from threads outside the caller's context.
    payload: dict[str, Any] = {
        "args": args,
        "minor": ctx.minor,
        "options": ctx.options,
        "jobs": str(ctx.jobs_dir),
    }
    command = [sys.executable, "-m", "shape.bridge.profile_worker"]
    if requested is not None:
        with tempfile.TemporaryDirectory(prefix="shape-profile-") as directory:
            marker = Path(directory) / "cancel"
            payload["cancel_marker"] = str(marker)
            with subprocess.Popen(
                command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL
            ) as worker:
                data: bytes | None = dumps(payload).encode("ascii")
                while True:
                    if requested():
                        marker.touch()
                        stdout, _ = worker.communicate(data)
                        break
                    try:
                        stdout, _ = worker.communicate(data, timeout=0.1)
                        break
                    except subprocess.TimeoutExpired:
                        # On retry communicate continues sending/draining the same pipes.
                        data = None
                returncode = worker.returncode
    else:
        completed = subprocess.run(
            command,
            input=dumps(payload).encode("ascii"),
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            check=False,
        )
        stdout, returncode = completed.stdout, completed.returncode
    if returncode != 0:
        raise BridgeError("internal.error", "the credentialed profile worker ended unexpectedly")
    try:
        response = json.loads(stdout)
    except (ValueError, RecursionError):
        # A broken worker reply can contain diagnostics. Never quote it.
        raise BridgeError(
            "internal.error", "invalid reply from the credentialed profile worker"
        ) from None
    ctx.warnings.extend(response["warnings"])
    if response.get("cancelled") is True:
        raise JobCancelled()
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
        marker = Path(payload["cancel_marker"]) if "cancel_marker" in payload else None
        response: dict[str, Any] = {}
        try:
            options = dict(args.get("source_options", {}))
            for key, reference in sql_server_references(args).items():
                value = resolve_reference(reference)
                secrets.append(value)
                options[key] = value
            args["source_options"] = options
            response["result"] = profile_source(
                args,
                ctx,
                secrets=tuple(filter(None, secrets)),
                requested=marker.exists if marker is not None else None,
            )
        except ProfileCancelled as exc:
            if marker is not None:
                response["cancelled"] = True
            else:
                response["error"] = to_bridge_error(exc, *secrets).to_dict()
        except Exception as exc:
            response["error"] = to_bridge_error(exc, *secrets).to_dict()
        response["warnings"] = ctx.warnings
        pipe.write(dumps(protected_json(response, *secrets)).encode("ascii"))


if __name__ == "__main__":
    _run()
