"""Admin routes for signed waiver Evidence Packages (read-only)."""

from __future__ import annotations

from pathlib import Path
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import FileResponse

from core.models.signed_waiver import SignedWaiver
from core.services.file_storage_service import FileStorageService
from core.services.waiver_pdf_service import WaiverPdfService
from server.base_models.signed_waiver import SignedWaiverAdminDetail, SignedWaiverListItem
from utils.dependencies import require_admin_key
from utils.mongo_query import first_with_related

router = APIRouter(
    prefix="/waivers",
    tags=["Admin Waivers"],
    dependencies=[Depends(require_admin_key)],
)


@router.get("", response_model=List[SignedWaiverListItem])
async def list_waivers(
    event_id: Optional[str] = Query(None),
    racer_id: Optional[str] = Query(None),
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
):
    qs = SignedWaiver.objects
    if event_id:
        qs = qs.filter(event=event_id)
    if racer_id:
        qs = qs.filter(racer=racer_id)
    docs = qs.order_by("-signed_at_utc").select_related()
    return [SignedWaiverListItem.from_mongo(doc) for doc in docs[offset : offset + limit]]


@router.get("/{waiver_id}", response_model=SignedWaiverAdminDetail)
async def get_waiver(waiver_id: str):
    doc = first_with_related(SignedWaiver.objects(id=waiver_id))
    if not doc:
        raise HTTPException(404, "Waiver not found")
    return SignedWaiverAdminDetail.from_mongo(doc)


def _serve_private_file(storage_key: str | None, *, label: str) -> FileResponse:
    if not storage_key:
        raise HTTPException(404, f"No {label} on file")
    path = FileStorageService.get_path(storage_key)
    if not path.exists():
        raise HTTPException(404, f"{label} file not found")
    media = "image/png" if path.suffix.lower() == ".png" else "image/jpeg"
    return FileResponse(path, media_type=media, filename=path.name)


@router.get("/{waiver_id}/government-id")
async def get_government_id(
    waiver_id: str,
    side: str = Query("front"),
):
    doc = SignedWaiver.objects(id=waiver_id).first()
    if not doc:
        raise HTTPException(404, "Waiver not found")
    if side == "back":
        return _serve_private_file(doc.government_id_back_storage_key, label="government ID back")
    return _serve_private_file(doc.government_id_front_storage_key, label="government ID front")


@router.get("/{waiver_id}/selfie")
async def get_selfie(waiver_id: str):
    doc = SignedWaiver.objects(id=waiver_id).first()
    if not doc:
        raise HTTPException(404, "Waiver not found")
    return _serve_private_file(doc.selfie_photo_storage_key, label="selfie")


@router.get("/{waiver_id}/signature")
async def get_signature(waiver_id: str):
    doc = SignedWaiver.objects(id=waiver_id).first()
    if not doc:
        raise HTTPException(404, "Waiver not found")
    return _serve_private_file(doc.drawn_signature_storage_key, label="signature")


@router.get("/{waiver_id}/pdf")
async def get_waiver_pdf(waiver_id: str):
    doc = first_with_related(SignedWaiver.objects(id=waiver_id))
    if not doc:
        raise HTTPException(404, "Waiver not found")
    pdf_path = WaiverPdfService.generate(doc, verify_hashes=True)
    return FileResponse(
        pdf_path,
        media_type="application/pdf",
        filename=f"waiver_{waiver_id}.pdf",
    )
