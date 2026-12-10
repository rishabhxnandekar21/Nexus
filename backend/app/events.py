"""In-process Server-Sent Events (SSE) broadcaster for live UI updates."""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncGenerator
from datetime import datetime, timezone
from typing import Any


class EventBus:
    def __init__(self) -> None:
        self._subscribers: set[asyncio.Queue[str]] = set()
        self._loops: dict[int, asyncio.AbstractEventLoop] = {}

    def subscribe(self) -> asyncio.Queue[str]:
        q: asyncio.Queue[str] = asyncio.Queue(maxsize=100)
        self._subscribers.add(q)
        try:
            self._loops[id(q)] = asyncio.get_running_loop()
        except RuntimeError:
            pass
        return q

    def unsubscribe(self, q: asyncio.Queue[str]) -> None:
        self._subscribers.discard(q)
        self._loops.pop(id(q), None)

    def publish(self, event_type: str, payload: dict[str, Any] | None = None) -> None:
        message = json.dumps(
            {
                "type": event_type,
                "payload": payload or {},
                "timestamp": datetime.now(timezone.utc).isoformat(),
            }
        )
        # Most publishers are sync route handlers running in FastAPI's thread
        # pool. asyncio.Queue is not thread-safe: put_nowait from a worker thread
        # does not reliably wake the SSE consumer, so an event could sit unseen
        # until the next 25 s keepalive. Hand the put to the queue's own loop.
        for q in list(self._subscribers):
            loop = self._loops.get(id(q))
            if loop is not None and loop.is_running():
                try:
                    running = asyncio.get_running_loop()
                except RuntimeError:
                    running = None
                if running is not loop:
                    loop.call_soon_threadsafe(self._put, q, message)
                    continue
            self._put(q, message)

    def _put(self, q: asyncio.Queue[str], message: str) -> None:
        try:
            q.put_nowait(message)
        except asyncio.QueueFull:
            self.unsubscribe(q)

    async def stream(self, q: asyncio.Queue[str]) -> AsyncGenerator[str, None]:
        try:
            yield f"data: {json.dumps({'type': 'connected'})}\n\n"
            while True:
                try:
                    msg = await asyncio.wait_for(q.get(), timeout=25.0)
                    yield f"data: {msg}\n\n"
                except asyncio.TimeoutError:
                    yield ": keepalive\n\n"
        finally:
            self.unsubscribe(q)


bus = EventBus()
