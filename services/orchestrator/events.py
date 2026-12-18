"""Per-scan event log streamed to the UI over SSE (node started/completed/failed, A2A hops, decisions).

Events are kept in memory for live streaming and flushed into the run record (memory store) so the
timeline and A2A trace remain visible after the scan finishes or the orchestrator restarts.
"""
from __future__ import annotations

import asyncio
import threading
import time
from collections import defaultdict
from typing import Any

from common.models import utcnow

TERMINAL = {"completed", "failed", "awaiting_review", "overridden", "rejected"}


class EventBus:
    def __init__(self) -> None:
        self._events: dict[str, list[dict]] = defaultdict(list)
        self._lock = threading.Lock()
        self._waiters: dict[str, list[asyncio.Event]] = defaultdict(list)

    def emit(self, _scan_id: str, _type: str, /, **data: Any) -> dict:
        scan_id = _scan_id
        ev = {"seq": 0, "ts": utcnow(), "t": round(time.time(), 3), **data, "type": _type}
        with self._lock:
            ev["seq"] = len(self._events[scan_id])
            self._events[scan_id].append(ev)
            waiters = list(self._waiters.get(scan_id, []))
        for w in waiters:
            try:
                w._loop.call_soon_threadsafe(w.set)  # type: ignore[attr-defined]
            except (AttributeError, RuntimeError):
                w.set()
        return ev

    def since(self, scan_id: str, seq: int = 0) -> list[dict]:
        with self._lock:
            return list(self._events.get(scan_id, [])[seq:])

    def all(self, scan_id: str) -> list[dict]:
        return self.since(scan_id, 0)

    def load(self, scan_id: str, events: list[dict]) -> None:
        with self._lock:
            if not self._events.get(scan_id):
                self._events[scan_id] = list(events)

    async def wait(self, scan_id: str, timeout: float = 15.0) -> None:
        ev = asyncio.Event()
        ev._loop = asyncio.get_running_loop()  # type: ignore[attr-defined]
        with self._lock:
            self._waiters[scan_id].append(ev)
        try:
            await asyncio.wait_for(ev.wait(), timeout)
        except TimeoutError:
            pass
        finally:
            with self._lock:
                self._waiters[scan_id].remove(ev)


bus = EventBus()
