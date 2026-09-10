"""WebSocket fan-out for /live.

One broadcast per tick, dead sockets dropped silently. A disconnected dashboard
must never raise into the pipeline loop -- and, just as importantly, must never
SLOW it down.

Sending serially with a bare `await` looks harmless and is not: a half-open
socket (browser refreshed, laptop slept, proxy died) accepts no data and the
send blocks until the OS gives up, which can be tens of seconds. Because the
pipeline awaits this broadcast inside its own tick loop, one such socket stalls
ingestion for every station. Measured before the fix: the pipeline advanced 1
tick in 20 seconds instead of 10, after a handful of page reloads had leaked
sockets. Sends are therefore concurrent and individually timed out.
"""
from __future__ import annotations

import asyncio
import json
from datetime import datetime
from typing import Any

from fastapi import WebSocket

# Generous enough for a laptop on bad wifi, short enough that a dead socket
# cannot hold up the next tick.
SEND_TIMEOUT = 2.0


def _default(o: Any):
    if isinstance(o, datetime):
        return o.isoformat()
    raise TypeError(f"not JSON serialisable: {type(o)}")


class ConnectionManager:
    def __init__(self) -> None:
        self.active: list[WebSocket] = []

    async def connect(self, ws: WebSocket) -> None:
        await ws.accept()
        self.active.append(ws)

    def disconnect(self, ws: WebSocket) -> None:
        if ws in self.active:
            self.active.remove(ws)

    async def _send(self, ws: WebSocket, msg: str) -> bool:
        try:
            await asyncio.wait_for(ws.send_text(msg), timeout=SEND_TIMEOUT)
            return True
        except Exception:                    # noqa: BLE001 - incl. TimeoutError
            return False

    async def broadcast(self, payload: dict) -> None:
        if not self.active:
            return
        msg = json.dumps(payload, default=_default)
        targets = list(self.active)
        results = await asyncio.gather(
            *(self._send(ws, msg) for ws in targets), return_exceptions=True)
        for ws, ok in zip(targets, results):
            if ok is not True:
                self.disconnect(ws)


manager = ConnectionManager()
