"""Event-scoped waiver sessions and immutable Evidence Packages."""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from datetime import datetime
from typing import Any
from uuid import uuid4

from fastapi import HTTPException, UploadFile

from core.constants.government_id_type import GovernmentIdType
from core.models.event import Event, EventStatus, resolve_event_status
from core.models.hydrodrags import HydroDragsConfig
from core.models.racer import Racer
from core.models.registration import EventRegistration
from core.models.signed_waiver import SignedWaiver
from core.models.waiver_session import WaiverSession
from core.services.file_storage_service import ALLOWED_IMAGE_EXTENSIONS, FileStorageService
from utils import coerce_utc_aware, utcnow

logger = logging.getLogger(__name__)


@dataclass
class EventSnapshot:
    event_id: str
    event_name: str
    event_start_date: datetime
    event_end_date: datetime | None
    venue_name: str | None
    venue_address: str | None


def get_signed_event_waiver(event: Event | str | Any, racer: Racer | str | Any) -> SignedWaiver | None:
    event_id = str(getattr(event, "id", event))
    racer_id = str(getattr(racer, "id", racer))
    return (
        SignedWaiver.objects(
            event=event_id,
            racer=racer_id,
            superseded_at=None,
        )
        .order_by("-signed_at_utc")
        .first()
    )


def has_signed_event_waiver(event: Event | str | Any, racer: Racer | str | Any) -> bool:
    return get_signed_event_waiver(event, racer) is not None


def registration_is_eligible(reg: EventRegistration) -> bool:
    if not reg.is_paid:
        return False
    return has_signed_event_waiver(reg.event, reg.racer)


def event_is_completed(event: Event) -> bool:
    return resolve_event_status(event.event_status, event.registration_status) == EventStatus.COMPLETED.value


def racer_is_registered_for_event(event: Event, racer: Racer) -> bool:
    return EventRegistration.objects(event=event, racer=racer).first() is not None


def list_manual_waiver_events(racer: Racer) -> list[dict[str, Any]]:
    """Events the racer is registered for that have not ended (manual waiver entry)."""
    regs = EventRegistration.objects(racer=racer).select_related()
    by_event: dict[str, dict[str, Any]] = {}

    for reg in regs:
        event = reg.event
        if not event:
            continue
        event_id = str(event.id)
        if event_id in by_event or event_is_completed(event):
            continue

        service = WaiverService(event=event, racer=racer)
        status = service.get_status()
        by_event[event_id] = {
            "event_id": event_id,
            "event_name": event.name,
            "event_start_date": event.start_date,
            "event_end_date": event.end_date,
            "event_status": resolve_event_status(
                event.event_status,
                event.registration_status,
            ),
            "has_signed_waiver": status["has_signed_waiver"],
            "signed_waiver_id": status["signed_waiver_id"],
            "active_session_id": status["active_session_id"],
        }

    return sorted(
        by_event.values(),
        key=lambda row: row["event_start_date"] or utcnow(),
    )


def build_event_snapshot(event: Event) -> EventSnapshot:
    loc = event.location
    venue_name = loc.name if loc else None
    venue_address = None
    if loc:
        venue_address = loc.full_address or ", ".join(
            p for p in [loc.address, loc.city, loc.state, loc.zip_code, loc.country] if p
        )
    return EventSnapshot(
        event_id=str(event.id),
        event_name=event.name,
        event_start_date=event.start_date,
        event_end_date=event.end_date,
        venue_name=venue_name,
        venue_address=venue_address or None,
    )


def render_waiver_text(config: HydroDragsConfig, event: Event) -> tuple[str, int]:
    waiver = config.waiver
    if not waiver or not waiver.content:
        raise ValueError("Waiver template is not configured")

    snap = build_event_snapshot(event)
    version_number = int(waiver.version_number or 1)

    dates = snap.event_start_date.strftime("%B %d, %Y")
    if snap.event_end_date:
        dates = (
            f"{snap.event_start_date.strftime('%B %d, %Y')} – "
            f"{snap.event_end_date.strftime('%B %d, %Y')}"
        )

    venue_block = ""
    if snap.venue_name or snap.venue_address:
        parts = [p for p in [snap.venue_name, snap.venue_address] if p]
        venue_block = f"<p><strong>Venue:</strong> {' — '.join(parts)}</p>"

    event_block = f"""
<div class="event-waiver-snapshot">
  <p><strong>Event:</strong> {snap.event_name}</p>
  <p><strong>Event Dates:</strong> {dates}</p>
  {venue_block}
</div>
"""

    body = waiver.content.strip()
    rendered = f"{event_block}\n<hr/>\n{body}"
    return rendered, version_number


class WaiverService:
    def __init__(self, *, event: Event, racer: Racer):
        self.event = event
        self.racer = racer

    def get_status(self) -> dict[str, Any]:
        signed = get_signed_event_waiver(self.event, self.racer)
        active = self.get_active_session()
        return {
            "has_signed_waiver": signed is not None,
            "signed_waiver_id": str(signed.id) if signed else None,
            "active_session_id": str(active.id) if active else None,
        }

    def get_active_session(self) -> WaiverSession | None:
        return WaiverSession.objects(
            event=self.event,
            racer=self.racer,
            status="active",
        ).first()

    def create_or_resume_session(self) -> WaiverSession:
        if has_signed_event_waiver(self.event, self.racer):
            raise HTTPException(400, "A signed waiver already exists for this event")

        existing = self.get_active_session()
        if existing:
            if _session_is_expired(existing.expires_at):
                existing.status = "expired"
                existing.save()
                FileStorageService.delete_temp_directory(str(existing.id))
            else:
                return existing

        for old in WaiverSession.objects(
            event=self.event, racer=self.racer, status="active"
        ):
            old.status = "abandoned"
            old.save()
            FileStorageService.delete_temp_directory(str(old.id))

        session = WaiverSession(
            event=self.event,
            racer=self.racer,
            status="active",
            expires_at=WaiverSession.default_expires_at(),
        )
        session.save()
        return session

    def create_replacement_session(self) -> WaiverSession:
        """Start a fresh waiver session for manual re-sign (account settings)."""
        if event_is_completed(self.event):
            raise HTTPException(400, "This event has ended; waiver signing is no longer available")
        if not racer_is_registered_for_event(self.event, self.racer):
            raise HTTPException(403, "You are not registered for this event")

        for old in WaiverSession.objects(
            event=self.event, racer=self.racer, status="active"
        ):
            old.status = "abandoned"
            old.save()
            FileStorageService.delete_temp_directory(str(old.id))

        session = WaiverSession(
            event=self.event,
            racer=self.racer,
            status="active",
            expires_at=WaiverSession.default_expires_at(),
        )
        session.save()
        return session

    def get_session_for_racer(self, session_id: str) -> WaiverSession:
        session = WaiverSession.objects(id=session_id).first()
        if not session:
            raise HTTPException(404, "Waiver session not found")
        if str(session.racer.id) != str(self.racer.id):
            raise HTTPException(403, "Not authorized for this waiver session")
        if session.status != "active":
            raise HTTPException(400, f"Waiver session is {session.status}")
        if _session_is_expired(session.expires_at):
            session.status = "expired"
            session.save()
            FileStorageService.delete_temp_directory(str(session.id))
            raise HTTPException(410, "Waiver session has expired")
        return session

    def session_detail(self, session: WaiverSession) -> dict[str, Any]:
        config = HydroDragsConfig.get()
        waiver_text, waiver_version = render_waiver_text(config, self.event)
        snap = build_event_snapshot(self.event)
        return {
            "session_id": str(session.id),
            "event_id": snap.event_id,
            "event_name": snap.event_name,
            "event_start_date": snap.event_start_date,
            "event_end_date": snap.event_end_date,
            "venue_name": snap.venue_name,
            "venue_address": snap.venue_address,
            "waiver_text": waiver_text,
            "waiver_version": waiver_version,
            "government_id_type": session.government_id_type,
            "government_id_front_uploaded": session.government_id_front_uploaded,
            "government_id_back_uploaded": session.government_id_back_uploaded,
            "selfie_uploaded": session.selfie_uploaded,
            "expires_at": session.expires_at,
        }

    async def upload_government_id(
        self,
        session: WaiverSession,
        *,
        side: str,
        id_type: str,
        file: UploadFile,
    ) -> WaiverSession:
        if side not in ("front", "back"):
            raise HTTPException(400, "side must be front or back")
        if not GovernmentIdType.is_valid(id_type):
            raise HTTPException(400, "Invalid government_id_type")

        data = await file.read()
        ext = _ext_from_upload(file.filename, default=".jpg")
        FileStorageService.validate_image(data, filename=f"x{ext}")

        session_id = str(session.id)
        if side == "front":
            filename = FileStorageService.new_filename("government_id_front", ext)
            key = FileStorageService.store_temp(session_id, filename, data)
            session.government_id_front_key = key
            session.government_id_front_uploaded = True
            session.government_id_type = id_type
        else:
            filename = FileStorageService.new_filename("government_id_back", ext)
            key = FileStorageService.store_temp(session_id, filename, data)
            session.government_id_back_key = key
            session.government_id_back_uploaded = True
            if not session.government_id_type:
                session.government_id_type = id_type

        session.save()
        return session

    async def upload_selfie(self, session: WaiverSession, *, file: UploadFile) -> WaiverSession:
        data = await file.read()
        if not data:
            raise HTTPException(400, "Selfie image is required")
        ext = _ext_from_upload(file.filename, default=".jpg")
        FileStorageService.validate_image(data, filename=f"x{ext}")

        session_id = str(session.id)
        filename = FileStorageService.new_filename("selfie", ext)
        key = FileStorageService.store_temp(session_id, filename, data)
        session.selfie_key = key
        session.selfie_uploaded = True
        session.save()
        return session

    def abandon_session(self, session: WaiverSession) -> None:
        session.status = "abandoned"
        session.save()
        FileStorageService.delete_temp_directory(str(session.id))

    def sign_waiver(
        self,
        session: WaiverSession,
        *,
        typed_legal_name: str,
        signature_bytes: bytes,
        confirmed_identity: bool,
        confirmed_read: bool,
        evidence: dict[str, Any],
        ip_address: str | None = None,
        user_agent: str | None = None,
    ) -> SignedWaiver:
        if not session.government_id_front_uploaded or not session.selfie_uploaded:
            raise HTTPException(400, "Government ID (front) and selfie are required before signing")
        if not confirmed_identity or not confirmed_read:
            raise HTTPException(400, "Identity and read confirmations are required")
        if not typed_legal_name.strip():
            raise HTTPException(400, "Typed legal name is required")

        existing_signed = get_signed_event_waiver(self.event, self.racer)

        FileStorageService.validate_signature(signature_bytes, filename="signature.png")

        config = HydroDragsConfig.get()
        waiver_text, waiver_version = render_waiver_text(config, self.event)
        snap = build_event_snapshot(self.event)

        session_id = str(session.id)
        waiver_id = uuid4().hex

        sig_filename = FileStorageService.new_filename("signature", ".png")
        sig_temp_key = FileStorageService.store_temp(session_id, sig_filename, signature_bytes)

        files_to_promote = {
            "government_id_front": session.government_id_front_key,
            "selfie": session.selfie_key,
            "signature": sig_temp_key,
        }
        if session.government_id_back_key:
            files_to_promote["government_id_back"] = session.government_id_back_key

        promoted = FileStorageService.promote_temp_to_permanent(session_id, waiver_id, files_to_promote)

        front_path = FileStorageService.get_path(promoted["government_id_front"])
        selfie_path = FileStorageService.get_path(promoted["selfie"])
        sig_path = FileStorageService.get_path(promoted["signature"])

        front_bytes = front_path.read_bytes()
        selfie_bytes = selfie_path.read_bytes()
        sig_bytes = sig_path.read_bytes()

        back_sha = None
        back_key = promoted.get("government_id_back")
        if back_key:
            back_sha = FileStorageService.sha256(FileStorageService.get_path(back_key).read_bytes())

        device_ts = evidence.get("device_timestamp")
        parsed_device_ts = None
        if device_ts:
            try:
                parsed_device_ts = datetime.fromisoformat(str(device_ts).replace("Z", "+00:00"))
            except ValueError:
                parsed_device_ts = None

        signed = SignedWaiver(
            event=self.event,
            racer=self.racer,
            waiver_version=waiver_version,
            waiver_text=waiver_text,
            waiver_sha256=FileStorageService.sha256(waiver_text.encode("utf-8")),
            government_id_type=session.government_id_type or GovernmentIdType.DRIVER_LICENSE,
            government_id_front_storage_key=promoted["government_id_front"],
            government_id_back_storage_key=back_key,
            government_id_front_sha256=FileStorageService.sha256(front_bytes),
            government_id_back_sha256=back_sha,
            selfie_photo_storage_key=promoted["selfie"],
            selfie_sha256=FileStorageService.sha256(selfie_bytes),
            typed_legal_name=typed_legal_name.strip(),
            drawn_signature_storage_key=promoted["signature"],
            signature_sha256=FileStorageService.sha256(sig_bytes),
            confirmed_identity=True,
            confirmed_read=True,
            signed_at_utc=utcnow(),
            device_timestamp=parsed_device_ts,
            timezone_name=evidence.get("timezone_name"),
            timezone_offset_minutes=evidence.get("timezone_offset_minutes"),
            ip_address=ip_address,
            user_agent=user_agent,
            platform=evidence.get("platform"),
            operating_system=evidence.get("operating_system"),
            app_version=evidence.get("app_version"),
            build_number=evidence.get("build_number"),
            device_model=evidence.get("device_model"),
            locale=evidence.get("locale"),
            gps_available=bool(evidence.get("gps_available")),
            gps_latitude=evidence.get("gps_latitude"),
            gps_longitude=evidence.get("gps_longitude"),
            event_id=snap.event_id,
            event_name=snap.event_name,
            event_start_date=snap.event_start_date,
            event_end_date=snap.event_end_date,
            venue_name=snap.venue_name,
            venue_address=snap.venue_address,
            authenticated_email=self.racer.email,
            authenticated_phone=self.racer.phone,
        )
        signed.save()

        if existing_signed and str(existing_signed.id) != str(signed.id):
            existing_signed.superseded_at = utcnow()
            existing_signed.superseded_by = signed
            existing_signed.save()

        session.delete()
        return signed


def _session_is_expired(expires_at) -> bool:
    exp = coerce_utc_aware(expires_at)
    return exp is not None and exp < utcnow()


def _ext_from_upload(filename: str | None, *, default: str) -> str:
    if not filename:
        return default
    ext = "." + filename.rsplit(".", 1)[-1].lower() if "." in filename else default
    if ext.lower() in ALLOWED_IMAGE_EXTENSIONS:
        return ext.lower()
    return default


def require_signed_waiver_for_payment(event: Event, racer: Racer) -> None:
    if not has_signed_event_waiver(event, racer):
        raise HTTPException(
            400,
            "A signed event waiver is required before payment. Complete the waiver step first.",
        )
