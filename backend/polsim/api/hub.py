"""WebSocket fan-out. Event batches are flushed at most every 100 ms; status deltas at most 4 per second."""

import asyncio
import contextlib
from collections.abc import Callable

from ..contracts.events import RunStatus, SimEvent, StateDelta, WsMessage

EVENT_FLUSH_S = 0.1
DELTA_PERIOD_S = 0.25
CLIENT_QUEUE = 2000


class Hub:
    def __init__(self, status_fn: Callable[[], RunStatus]):
        self._status_fn = status_fn
        self.clients: set[asyncio.Queue[str]] = set()
        self._buffer: list[SimEvent] = []
        self._flush_handle: asyncio.TimerHandle | None = None
        self._delta_task: asyncio.Task[None] | None = None
        self._last_delta = ""

    def start(self) -> None:
        if self._delta_task is None:
            self._delta_task = asyncio.create_task(self._delta_loop())

    async def stop(self) -> None:
        if self._delta_task is not None:
            self._delta_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._delta_task
            self._delta_task = None
        if self._flush_handle is not None:
            self._flush_handle.cancel()
            self._flush_handle = None

    def hello(self) -> str:
        return WsMessage(kind="hello", delta=StateDelta(status=self._status_fn())).model_dump_json()

    def connect(self) -> asyncio.Queue[str]:
        q: asyncio.Queue[str] = asyncio.Queue(maxsize=CLIENT_QUEUE)
        q.put_nowait(self.hello())
        self.clients.add(q)
        return q

    def disconnect(self, q: asyncio.Queue[str]) -> None:
        self.clients.discard(q)

    def publish_events(self, events: list[SimEvent]) -> None:
        """Called by the simulation after each commit (on the event loop)."""
        self._buffer.extend(events)
        if self._flush_handle is None:
            self._flush_handle = asyncio.get_running_loop().call_later(EVENT_FLUSH_S, self.flush)

    def flush(self) -> None:
        self._flush_handle = None
        if not self._buffer:
            return
        batch, self._buffer = self._buffer, []
        self._broadcast(WsMessage(kind="events", events=batch).model_dump_json())

    def _broadcast(self, text: str) -> None:
        for q in list(self.clients):
            try:
                q.put_nowait(text)
            except asyncio.QueueFull:
                self.clients.discard(q)  # too slow: drop; the client reconnects and refetches state

    async def _delta_loop(self) -> None:
        while True:
            await asyncio.sleep(DELTA_PERIOD_S)
            if not self.clients:
                continue
            text = WsMessage(kind="delta", delta=StateDelta(status=self._status_fn())).model_dump_json()
            if text != self._last_delta:
                self._last_delta = text
                self._broadcast(text)
