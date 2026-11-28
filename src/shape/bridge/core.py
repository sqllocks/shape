"""The bridge core: one request in, one response out, and it never raises (P6-11)."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

from shape.bridge.context import Context
from shape.bridge.credentials import mask_token, source_token
from shape.bridge.errors import to_bridge_error
from shape.bridge.handlers.common import jsonable
from shape.bridge.jobs import Jobs, JobStore, default_jobs_dir, describe, drain
from shape.bridge.protocol import (
    BridgeError,
    Request,
    decode_request,
    error_response,
    ok_response,
    validate_request,
)
from shape.bridge.registry import COMMANDS
from shape.bridge.spec import Command, check_args, check_options, minor_of


class Bridge:
    """Serves requests against one jobs directory.

    ``handle`` takes a request (its JSON text or the decoded object) and returns the response
    object. Whatever goes wrong becomes an error response; only ``KeyboardInterrupt`` and
    ``SystemExit`` pass through."""

    def __init__(self, jobs_dir: str | Path | None = None) -> None:
        root = Path(jobs_dir) if jobs_dir is not None else default_jobs_dir()
        root = root.absolute()  # result paths are given to a client that may run elsewhere
        self.jobs = Jobs(JobStore(root))

    def handle(self, raw: str | bytes | Any) -> dict[str, Any]:
        token = ""
        try:
            raw = decode_request(raw)
            if isinstance(raw, dict) and raw.get("command") == "profile":
                raw_args = raw.get("args")
                if isinstance(raw_args, dict):
                    token = source_token(raw_args)
            request = validate_request(raw)
        except BridgeError as exc:
            return mask_token(error_response(exc, request_id=exc.request_id), token)
        except Exception as exc:
            return mask_token(error_response(to_bridge_error(exc, token)), token)
        command: Command | None = None
        context = Context(self.jobs, minor=request.minor)
        try:
            command = COMMANDS.get(request.command)
            if command is None or minor_of(command.since) > request.minor:
                raise _unknown_command(request)
            result = jsonable(self._run(command, request, context))
        except Exception as exc:
            response = error_response(
                to_bridge_error(exc, token),
                request_id=request.id,
                command=request.command,
                warnings=[*request.warnings, *context.warnings],
            )
        else:
            response = ok_response(request, result, context.warnings)
        return mask_token(response, token)

    def close(self, timeout: float = 300.0) -> None:
        """Request cancellation of cooperative jobs and wait up to ``timeout`` seconds."""
        drain(self.jobs, timeout)

    def _run(self, command: Command, request: Request, context: Context) -> Any:
        args = check_args(command, request.args, request.minor)
        options = check_options(request.options)
        context.options = options
        wants_job = bool(options.get("async"))
        if wants_job and not (command.job or command.always_job):
            raise BridgeError(
                "usage.invalid_argument",
                f"{command.name} does not run as a job: drop options.async",
            )
        if not (wants_job or command.always_job):
            return command.handler(args, context)
        if command.prepare is not None:
            command.prepare(args, context)  # a bad request leaves no failed job behind
        cancellable = command.can_cancel(request.api_version)
        record = self.jobs.start(
            command.name,
            args,
            options,
            lambda job_context: command.handler(args, job_context),
            _job_context(self.jobs, options, request.minor, cancellable),
            cancellable=cancellable,
        )
        return command.started(record) if command.started else describe(record)


def _unknown_command(request: Request) -> BridgeError:
    """``usage.unknown_command`` as the minor the request is served as would give it: the list
    names only the commands of that minor, and a command added later says which version has it."""
    known = [n for n, c in COMMANDS.items() if minor_of(c.since) <= request.minor]
    hint = f"the commands are: {', '.join(known)}"
    later = COMMANDS.get(request.command)
    if later is not None:
        hint += f"; {request.command} needs api_version {later.since}"
    return BridgeError("usage.unknown_command", f"unknown command {request.command!r}", hint)


def _job_context(
    jobs: Jobs, options: dict[str, Any], minor: int, cancellable: bool
) -> Callable[[Any, Callable[[dict[str, Any]], None]], Context]:
    def make(cancel: Any, progress: Callable[[dict[str, Any]], None]) -> Context:
        return Context(
            jobs,
            options=options,
            cancel=cancel,
            progress=progress,
            in_job=True,
            minor=minor,
            cancellable=cancellable,
        )

    return make
