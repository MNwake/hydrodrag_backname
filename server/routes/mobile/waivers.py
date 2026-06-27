"""Mobile waiver session and signing routes."""

from __future__ import annotations

import json

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from starlette import status

from core.models.event import Event
from core.models.racer import Racer
from core.models.waiver_session import WaiverSession
from core.services.waiver_service import (
    WaiverService,
    get_signed_event_waiver,
    list_manual_waiver_events,
)
from server.base_models.signed_waiver import (
    SignedWaiverSummary,
    WaiverSignResponse,
)
from server.base_models.waiver_session import (
    EventManualWaiverItem,
    WaiverSessionCreateResponse,
    WaiverSessionDetail,
    WaiverSessionStatusResponse,
)
from utils.dependencies import get_current_racer
from utils.mongo_query import first_with_related

router = APIRouter(prefix="/mobile", tags=["Mobile Waivers"])


@router.get("/waivers/eligible-events", response_model=list[EventManualWaiverItem])
async def list_eligible_waiver_events(
    racer: Racer = Depends(get_current_racer),
):
    rows = list_manual_waiver_events(racer)
    return [EventManualWaiverItem(**row) for row in rows]


def _client_ip(request: Request) -> str | None:
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        return forwarded.split(",")[0].strip()
    if request.client:
        return request.client.host
    return None


@router.get("/events/{event_id}/waiver/status", response_model=WaiverSessionStatusResponse)
async def waiver_status(
    event_id: str,
    racer: Racer = Depends(get_current_racer),
):
    event = Event.objects(id=event_id).first()
    if not event:
        raise HTTPException(404, "Event not found")
    service = WaiverService(event=event, racer=racer)
    return WaiverSessionStatusResponse(**service.get_status())


@router.post("/events/{event_id}/waiver/session", response_model=WaiverSessionCreateResponse)
async def create_waiver_session(
    event_id: str,
    racer: Racer = Depends(get_current_racer),
):
    event = Event.objects(id=event_id).first()
    if not event:
        raise HTTPException(404, "Event not found")
    service = WaiverService(event=event, racer=racer)
    session = service.create_or_resume_session()
    return WaiverSessionCreateResponse(
        session_id=str(session.id),
        expires_at=session.expires_at,
    )


@router.post(
    "/events/{event_id}/waiver/replacement-session",
    response_model=WaiverSessionCreateResponse,
)
async def create_replacement_waiver_session(
    event_id: str,
    racer: Racer = Depends(get_current_racer),
):
    event = Event.objects(id=event_id).first()
    if not event:
        raise HTTPException(404, "Event not found")
    service = WaiverService(event=event, racer=racer)
    session = service.create_replacement_session()
    return WaiverSessionCreateResponse(
        session_id=str(session.id),
        expires_at=session.expires_at,
    )


@router.get("/waiver-sessions/{session_id}", response_model=WaiverSessionDetail)
async def get_waiver_session(
    session_id: str,
    racer: Racer = Depends(get_current_racer),
):
    session = first_with_related(WaiverSession.objects(id=session_id))
    if not session:
        raise HTTPException(404, "Waiver session not found")
    service = WaiverService(event=session.event, racer=racer)
    session = service.get_session_for_racer(session_id)
    return WaiverSessionDetail(**service.session_detail(session))


@router.post("/waiver-sessions/{session_id}/government-id")
async def upload_government_id(
    session_id: str,
    side: str = Form(...),
    id_type: str = Form(...),
    file: UploadFile = File(...),
    racer: Racer = Depends(get_current_racer),
):
    session = first_with_related(WaiverSession.objects(id=session_id))
    if not session:
        raise HTTPException(404, "Waiver session not found")
    service = WaiverService(event=session.event, racer=racer)
    session = service.get_session_for_racer(session_id)
    await service.upload_government_id(session, side=side, id_type=id_type, file=file)
    return {"ok": True, "side": side}


@router.post("/waiver-sessions/{session_id}/selfie")
async def upload_selfie(
    session_id: str,
    file: UploadFile = File(...),
    racer: Racer = Depends(get_current_racer),
):
    session = first_with_related(WaiverSession.objects(id=session_id))
    if not session:
        raise HTTPException(404, "Waiver session not found")
    service = WaiverService(event=session.event, racer=racer)
    session = service.get_session_for_racer(session_id)
    await service.upload_selfie(session, file=file)
    return {"ok": True}


@router.post("/waiver-sessions/{session_id}/sign", response_model=WaiverSignResponse)
async def sign_waiver(
    session_id: str,
    request: Request,
    typed_legal_name: str = Form(...),
    confirmed_identity: bool = Form(...),
    confirmed_read: bool = Form(...),
    evidence_json: str = Form("{}"),
    signature: UploadFile = File(...),
    racer: Racer = Depends(get_current_racer),
):
    session = first_with_related(WaiverSession.objects(id=session_id))
    if not session:
        raise HTTPException(404, "Waiver session not found")
    service = WaiverService(event=session.event, racer=racer)
    session = service.get_session_for_racer(session_id)
    sig_bytes = await signature.read()
    try:
        evidence = json.loads(evidence_json) if evidence_json else {}
    except json.JSONDecodeError:
        evidence = {}
    signed = service.sign_waiver(
        session,
        typed_legal_name=typed_legal_name,
        signature_bytes=sig_bytes,
        confirmed_identity=confirmed_identity,
        confirmed_read=confirmed_read,
        evidence=evidence,
        ip_address=_client_ip(request),
        user_agent=request.headers.get("user-agent"),
    )
    return WaiverSignResponse(waiver_id=str(signed.id), signed_at_utc=signed.signed_at_utc)


@router.delete("/waiver-sessions/{session_id}", status_code=status.HTTP_204_NO_CONTENT)
async def abandon_waiver_session(
    session_id: str,
    racer: Racer = Depends(get_current_racer),
):
    session = first_with_related(WaiverSession.objects(id=session_id))
    if not session:
        raise HTTPException(404, "Waiver session not found")
    service = WaiverService(event=session.event, racer=racer)
    session = service.get_session_for_racer(session_id)
    service.abandon_session(session)
