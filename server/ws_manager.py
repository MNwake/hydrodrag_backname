import json
import logging

from fastapi import WebSocket
from typing import Dict, Set

from fastapi.encoders import jsonable_encoder

logger = logging.getLogger(__name__)


class WebSocketManager:
    """
    Manages websocket connections grouped by channel (event_id).
    """

    def __init__(self):
        self._connections: Dict[str, Set[WebSocket]] = {}

    async def connect(self, channel: str, websocket: WebSocket):
        await websocket.accept()
        self._connections.setdefault(channel, set()).add(websocket)

        logger.info(
            "WS CONNECT channel=%s connections=%s",
            channel,
            len(self._connections[channel]),
        )

    def disconnect(self, channel: str, websocket: WebSocket):
        if channel not in self._connections:
            return
        self._connections[channel].discard(websocket)
        remaining = len(self._connections[channel])
        if remaining == 0:
            del self._connections[channel]
            logger.info("WS DISCONNECT channel=%s remaining=0 (channel closed)", channel)
        else:
            logger.info("WS DISCONNECT channel=%s remaining=%s", channel, remaining)

    async def broadcast(self, channel: str, payload: dict):
        if channel not in self._connections:
            return

        # ✅ Convert datetimes + Pydantic models safely
        encoded = jsonable_encoder(payload)
        message = json.dumps(encoded)

        dead = set()

        # Iterate over a snapshot to avoid set-size mutation edge cases.
        for ws in list(self._connections[channel]):
            try:
                await ws.send_text(message)
            except Exception:
                dead.add(ws)

        for ws in dead:
            self.disconnect(channel, ws)