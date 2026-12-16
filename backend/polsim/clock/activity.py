"""Registry of work in progress, so the UI can show what the clock is waiting on.

Governance code wraps long steps: `async with activity("Country D: floor vote"): ...`. The registry is module-level
and ctx-independent; the simulation reads it into `RunStatus.waiting_on`.
"""

import itertools
import threading
from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager, contextmanager

_lock = threading.Lock()
_active: dict[int, str] = {}
_ids = itertools.count(1)


def _enter(label: str) -> int:
    token = next(_ids)
    with _lock:
        _active[token] = label
    return token


def _leave(token: int) -> None:
    with _lock:
        _active.pop(token, None)


@asynccontextmanager
async def activity(label: str) -> AsyncIterator[None]:
    token = _enter(label)
    try:
        yield
    finally:
        _leave(token)


@contextmanager
def track(label: str) -> Iterator[None]:
    """Synchronous variant (also safe from worker threads)."""
    token = _enter(label)
    try:
        yield
    finally:
        _leave(token)


def active_labels() -> list[str]:
    """Distinct labels in the order they started."""
    with _lock:
        return list(dict.fromkeys(_active.values()))


def clear() -> None:
    with _lock:
        _active.clear()
