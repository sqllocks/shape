"""Cooperative cancellation for exact profiles, scoped to a single run."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from typing import ParamSpec, TypeVar

cancel_requested: ContextVar[Callable[[], bool] | None] = ContextVar(
    "profile_cancel_requested", default=None
)
_P = ParamSpec("_P")
_T = TypeVar("_T")


class ProfileCancelled(Exception):
    """The profile stopped at a cooperative cancellation checkpoint."""


@contextmanager
def profile_cancellation(requested: Callable[[], bool] | None) -> Iterator[None]:
    token = cancel_requested.set(requested)
    try:
        yield
    finally:
        cancel_requested.reset(token)


def checkpoint() -> None:
    requested = cancel_requested.get()
    if requested is not None and requested():
        raise ProfileCancelled("profile cancelled")


def collect_batches(batches: Iterator[_T]) -> list[_T]:
    """Read all URL batches for exact profiling, checking for cancellation between reads."""
    if cancel_requested.get() is None:
        return list(batches)
    collected = []
    try:
        checkpoint()
        for batch in batches:
            checkpoint()
            collected.append(batch)
        checkpoint()
    finally:
        close = getattr(batches, "close", None)
        if close is not None:
            close()
    return collected


def inherit_cancellation(task: Callable[_P, _T]) -> Callable[_P, _T]:
    """Carry the profile's cancel signal into a thread-pool task."""
    requested = cancel_requested.get()
    if requested is None:
        return task

    def run(*args: _P.args, **kwargs: _P.kwargs) -> _T:
        with profile_cancellation(requested):
            return task(*args, **kwargs)

    return run
