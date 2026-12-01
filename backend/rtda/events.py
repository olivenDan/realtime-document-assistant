"""Events to the dashboard: every connected WebSocket gets each event; publish() works from any thread."""

from __future__ import annotations

import asyncio
import logging
import time

log = logging.getLogger(__name__)


class EventBus:
    def __init__(self) -> None:
        self._loop: asyncio.AbstractEventLoop | None = None
        self._subscribers: set[asyncio.Queue] = set()

    def bind(self, loop: asyncio.AbstractEventLoop) -> None:
        self._loop = loop

    def subscribe(self) -> asyncio.Queue:
        queue: asyncio.Queue = asyncio.Queue(maxsize=500)
        self._subscribers.add(queue)
        return queue

    def unsubscribe(self, queue: asyncio.Queue) -> None:
        self._subscribers.discard(queue)

    def publish(self, kind: str, data: dict | list | None = None) -> None:
        event = {"type": kind, "time": time.time(), "data": data if data is not None else {}}
        if self._loop is None or self._loop.is_closed():
            return
        try:
            self._loop.call_soon_threadsafe(self._deliver, event)
        except RuntimeError:  # loop shutting down
            pass

    def _deliver(self, event: dict) -> None:
        for queue in list(self._subscribers):
            if queue.full():  # a client that does not read: drop its oldest event
                try:
                    queue.get_nowait()
                except asyncio.QueueEmpty:
                    pass
            queue.put_nowait(event)
