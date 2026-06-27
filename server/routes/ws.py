import logging

from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from fastapi.encoders import jsonable_encoder

from core.controllers.score_broadcaster import ws_manager
from core.controllers.speed_session_controller import SpeedSessionController
from core.models.event import Event, EventFormat

router = APIRouter(prefix="/ws", tags=["WebSockets"])
logger = logging.getLogger(__name__)


async def _send_initial_snapshot(websocket: WebSocket, event_id: str) -> None:
    event = Event.objects(id=event_id).first()
    if not event:
        return

    payload: dict = {
        "type": "event_snapshot",
        "event_id": event_id,
    }

    if event.format == EventFormat.TOP_SPEED.value:
        speed_sessions = []
        for cls in event.classes or []:
            class_key = cls.key
            controller = SpeedSessionController(event=event, class_key=class_key)
            class_payload = controller.build_ws_payload()
            speed_sessions.append({"class_key": class_key, **class_payload})

        payload["speed_sessions"] = speed_sessions

    await websocket.send_json(jsonable_encoder(payload))



@router.websocket("/events/{event_id}")
async def event_ws(websocket: WebSocket, event_id: str):
    channel = f"event:{event_id}"
    logger.debug("WS CONNECT REQUEST channel=%s", channel)
    try:
        await ws_manager.connect(channel, websocket)
        try:
            await _send_initial_snapshot(websocket, event_id)
        except Exception as e:
            logger.warning(
                "WS SNAPSHOT ERROR channel=%s error=%s",
                channel,
                e,
                exc_info=True,
            )
        while True:
            await websocket.receive()
    except (WebSocketDisconnect, RuntimeError):
        # RuntimeError happens after disconnect frame
        pass
    finally:
        ws_manager.disconnect(channel, websocket)