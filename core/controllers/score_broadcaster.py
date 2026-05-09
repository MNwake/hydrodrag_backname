import logging

from server.ws_manager import WebSocketManager

ws_manager = WebSocketManager()
logger = logging.getLogger(__name__)


class ScoreBroadcaster:
    """
    High-level broadcaster for live event scoring.
    """


    @staticmethod
    async def broadcast_brackets_payload(*, event_id: str, class_key: str | None, rounds_payload: list):
        channel = f"event:{event_id}"

        logger.info(
            "WS BROADCAST type=brackets_update channel=%s class=%s rounds=%s",
            channel,
            class_key,
            len(rounds_payload),
        )

        await ws_manager.broadcast(
            channel=f"event:{event_id}",
            payload={
                "type": "brackets_update",
                "event_id": event_id,
                "class_key": class_key,
                "rounds": rounds_payload,
            },
        )

    @staticmethod
    async def broadcast_speed_session_payload(
            *,
            event_id: str,
            class_key: str,
            payload: dict,
    ):
        channel = f"event:{event_id}"

        logger.info(
            "WS BROADCAST type=speed_session_update channel=%s class=%s",
            channel,
            class_key,
        )
        await ws_manager.broadcast(
            channel=f"event:{event_id}",
            payload={
                "type": "speed_session_update",
                "event_id": event_id,
                "class_key": class_key,
                **payload,
            },
        )