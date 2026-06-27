"""Admin routes for in-progress waiver sessions (read-only)."""

from __future__ import annotations

from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import FileResponse

from core.models.waiver_session import WaiverSession
from core.services.file_storage_service import FileStorageService
from server.base_models.waiver_session import WaiverSessionAdminDetail, WaiverSessionListItem
from utils.dependencies import require_admin_key
from utils.mongo_query import first_with_related

router = APIRouter(
    prefix="/waiver-sessions",
    tags=["Admin Waiver Sessions"],
    dependencies=[Depends(require_admin_key)],
)


@router.get("", response_model=List[WaiverSessionListItem])
async def list_waiver_sessions(
    racer_id: Optional[str] = Query(None),
    event_id: Optional[str] = Query(None),
    status: Optional[str] = Query(None),
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
):
    qs = WaiverSession.objects
    if racer_id:
        qs = qs.filter(racer=racer_id)
    if event_id:
        qs = qs.filter(event=event_id)
    if status:
        qs = qs.filter(status=status)
    docs = qs.order_by("-created_at").select_related()
    return [WaiverSessionListItem.from_mongo(doc) for doc in docs[offset : offset + limit]]


@router.get("/{session_id}", response_model=WaiverSessionAdminDetail)
async def get_waiver_session(session_id: str):
    doc = first_with_related(WaiverSession.objects(id=session_id))
    if not doc:
        raise HTTPException(404, "Waiver session not found")
    return WaiverSessionAdminDetail.from_mongo(doc)


def _serve_session_file(storage_key: str | None, *, label: str) -> FileResponse:
    if not storage_key:
        raise HTTPException(404, f"No {label} on file")
    path = FileStorageService.get_path(storage_key)
    if not path.exists():
        raise HTTPException(404, f"{label} file not found")
    media = "image/png" if path.suffix.lower() == ".png" else "image/jpeg"
    return FileResponse(path, media_type=media, filename=path.name)


@router.get("/{session_id}/government-id")
async def get_session_government_id(
    session_id: str,
    side: str = Query("front"),
):
    doc = WaiverSession.objects(id=session_id).first()
    if not doc:
        raise HTTPException(404, "Waiver session not found")
    if side == "back":
        return _serve_session_file(doc.government_id_back_key, label="government ID back")
    return _serve_session_file(doc.government_id_front_key, label="government ID front")


@router.get("/{session_id}/selfie")
async def get_session_selfie(session_id: str):
    doc = WaiverSession.objects(id=session_id).first()
    if not doc:
        raise HTTPException(404, "Waiver session not found")
    return _serve_session_file(doc.selfie_key, label="selfie")
