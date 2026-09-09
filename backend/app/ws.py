"""WebSocket fan-out for /live.

Kept deliberately dumb: one broadcast per tick, dead sockets dropped silently.
A disconnected dashboard must never raise into the pipeline loop.
"""
from __future__ import annotations

import json
from datetime import datetime
from typing import Any

from fastapi import WebSocket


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

    async def broadcast(self, payload: dict) -> None:
        if not self.active:
            return
        msg = json.dumps(payload, default=_default)
        for ws in list(self.active):
            try:
                await ws.send_text(msg)
            except Exception:                    # noqa: BLE001
                self.disconnect(ws)


manager = ConnectionManager()
