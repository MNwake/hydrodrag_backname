from fastapi import APIRouter, HTTPException, UploadFile, File, Query, Depends
from starlette.responses import FileResponse

from core.controllers.export_controller import ExportController
from core.models.event import Event
from core.controllers.event_controller import EventController

from server.base_models.event import (
    EventBase,
    EventCreate,
    DuplicateEventRequest,
    EventUpdate,
    EventResponse,
    EventListResponse,
)
from core.models.event import EventStatus
from utils.dependencies import require_admin_key

router = APIRouter(tags=["Admin Events"],
                   dependencies=[Depends(require_admin_key)],
                   prefix='/events'
                   )


@router.post("/", response_model=EventBase)
async def admin_create_event(payload: EventCreate):
    event = await EventController.create_event(payload)
    return EventBase.from_mongo(event)


@router.get("/{event_id}", response_model=EventResponse)
async def admin_get_event(event_id: str):
    event = Event.objects(id=event_id).first()
    if not event:
        raise HTTPException(404, "Event not found")
    return {"event": EventBase.from_mongo(event)}


@router.get("", response_model=EventListResponse)
async def admin_list_events(
    page: int = Query(1, ge=1),
    page_size: int = Query(100, ge=1, le=500),
    status: EventStatus | None = Query(default=None),
):
    query = Event.objects
    if status is not None:
        query = query.filter(event_status=status.value)
    total = query.count()

    events = (
        query.order_by("-start_date")
        .skip((page - 1) * page_size)
        .limit(page_size)
    )

    return {
        "events": [EventBase.from_mongo(e) for e in events],
        "total": total,
        "page": page,
        "page_size": page_size,
    }


@router.patch("/{event_id}", response_model=EventBase)
async def admin_update_event(event_id: str, payload: EventUpdate):
    event = Event.objects(id=event_id).first()
    if not event:
        raise HTTPException(404, "Event not found")
    if getattr(event, "event_status", None) == EventStatus.COMPLETED.value:
        raise HTTPException(409, "Completed events are read-only")

    updated = await EventController(event).update_event(payload)
    return EventBase.from_mongo(updated)


@router.delete("/{event_id}", status_code=204)
async def admin_delete_event(event_id: str):
    event = Event.objects(id=event_id).first()
    if not event:
        raise HTTPException(404, "Event not found")

    await EventController(event).delete_event()


@router.post("/{event_id}/image", response_model=EventBase)
async def admin_upload_event_image(
    event_id: str,
    file: UploadFile = File(...),
):
    event = Event.objects(id=event_id).first()
    if not event:
        raise HTTPException(404, "Event not found")

    updated = await EventController(event).update_event_image(file)
    return EventBase.from_mongo(updated)


@router.get("/{event_id}/classes/{class_key}/export-pdf")
async def admin_export_class_pdf(event_id: str, class_key: str):
    event = Event.objects(id=event_id).first()
    if not event:
        raise HTTPException(404, "Event not found")

    controller = ExportController(event=event, class_key=class_key)

    file_path = await controller.export_class_pdf()

    return FileResponse(
        path=str(file_path),
        media_type="application/pdf",
        filename=file_path.name,
    )


@router.post("/{event_id}/mark-complete", response_model=EventBase)
async def admin_mark_event_complete(event_id: str):
    event = Event.objects(id=event_id).first()
    if not event:
        raise HTTPException(404, "Event not found")
    updated = await EventController(event).mark_event_complete()
    return EventBase.from_mongo(updated)


@router.post("/{event_id}/duplicate", response_model=EventBase)
async def admin_duplicate_event(event_id: str, payload: DuplicateEventRequest):
    source_event = Event.objects(id=event_id).first()
    if not source_event:
        raise HTTPException(404, "Event not found")
    created = await EventController.duplicate_event(
        source_event,
        new_name=payload.name,
        start_date=payload.start_date,
        end_date=payload.end_date,
    )
    return EventBase.from_mongo(created)