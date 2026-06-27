"""Pydantic schemas for signed waiver Evidence Packages."""

from datetime import datetime
from typing import Optional

from pydantic import BaseModel, Field

from server.base_models import MongoReadModel


class WaiverSignEvidence(BaseModel):
    device_timestamp: Optional[str] = None
    timezone_name: Optional[str] = None
    timezone_offset_minutes: Optional[int] = None
    platform: Optional[str] = None
    operating_system: Optional[str] = None
    app_version: Optional[str] = None
    build_number: Optional[str] = None
    device_model: Optional[str] = None
    locale: Optional[str] = None
    gps_available: bool = False
    gps_latitude: Optional[float] = None
    gps_longitude: Optional[float] = None


class WaiverSignRequest(BaseModel):
    typed_legal_name: str = Field(min_length=1)
    confirmed_identity: bool
    confirmed_read: bool
    evidence: WaiverSignEvidence = Field(default_factory=WaiverSignEvidence)


class WaiverSignResponse(BaseModel):
    waiver_id: str
    signed_at_utc: datetime


class SignedWaiverSummary(MongoReadModel):
    id: str
    event_id: str
    event_name: str
    signed_at_utc: datetime
    waiver_version: int
    typed_legal_name: str


class SignedWaiverAdminDetail(MongoReadModel):
    id: str
    event_id: str
    event_name: str
    event_start_date: datetime
    event_end_date: Optional[datetime] = None
    venue_name: Optional[str] = None
    venue_address: Optional[str] = None
    racer_id: str
    racer_name: Optional[str] = None
    racer_email: Optional[str] = None
    waiver_version: int
    waiver_text: str
    waiver_sha256: str
    government_id_type: str
    government_id_front_sha256: str
    government_id_back_sha256: Optional[str] = None
    selfie_sha256: str
    signature_sha256: str
    typed_legal_name: str
    confirmed_identity: bool
    confirmed_read: bool
    signed_at_utc: datetime
    device_timestamp: Optional[datetime] = None
    timezone_name: Optional[str] = None
    timezone_offset_minutes: Optional[int] = None
    ip_address: Optional[str] = None
    user_agent: Optional[str] = None
    platform: Optional[str] = None
    operating_system: Optional[str] = None
    app_version: Optional[str] = None
    build_number: Optional[str] = None
    device_model: Optional[str] = None
    locale: Optional[str] = None
    gps_available: bool = False
    gps_latitude: Optional[float] = None
    gps_longitude: Optional[float] = None
    authenticated_email: Optional[str] = None
    authenticated_phone: Optional[str] = None
    has_government_id_back: bool = False

    @classmethod
    def from_mongo(cls, doc) -> "SignedWaiverAdminDetail":
        racer = getattr(doc, "racer", None)
        racer_name = None
        if racer:
            racer_name = getattr(racer, "full_name", None) or (
                f"{getattr(racer, 'first_name', '')} {getattr(racer, 'last_name', '')}".strip()
            )
        return cls(
            id=str(doc.id),
            event_id=doc.event_id,
            event_name=doc.event_name,
            event_start_date=doc.event_start_date,
            event_end_date=doc.event_end_date,
            venue_name=doc.venue_name,
            venue_address=doc.venue_address,
            racer_id=str(doc.racer.id) if doc.racer else "",
            racer_name=racer_name,
            racer_email=getattr(racer, "email", None) if racer else doc.authenticated_email,
            waiver_version=doc.waiver_version,
            waiver_text=doc.waiver_text,
            waiver_sha256=doc.waiver_sha256,
            government_id_type=doc.government_id_type,
            government_id_front_sha256=doc.government_id_front_sha256,
            government_id_back_sha256=doc.government_id_back_sha256,
            selfie_sha256=doc.selfie_sha256,
            signature_sha256=doc.signature_sha256,
            typed_legal_name=doc.typed_legal_name,
            confirmed_identity=doc.confirmed_identity,
            confirmed_read=doc.confirmed_read,
            signed_at_utc=doc.signed_at_utc,
            device_timestamp=doc.device_timestamp,
            timezone_name=doc.timezone_name,
            timezone_offset_minutes=doc.timezone_offset_minutes,
            ip_address=doc.ip_address,
            user_agent=doc.user_agent,
            platform=doc.platform,
            operating_system=doc.operating_system,
            app_version=doc.app_version,
            build_number=doc.build_number,
            device_model=doc.device_model,
            locale=doc.locale,
            gps_available=bool(doc.gps_available),
            gps_latitude=doc.gps_latitude,
            gps_longitude=doc.gps_longitude,
            authenticated_email=doc.authenticated_email,
            authenticated_phone=doc.authenticated_phone,
            has_government_id_back=bool(doc.government_id_back_storage_key),
        )


class SignedWaiverListItem(MongoReadModel):
    id: str
    event_id: str
    event_name: str
    racer_id: str
    racer_name: Optional[str] = None
    racer_email: Optional[str] = None
    signed_at_utc: datetime
    waiver_version: int
    typed_legal_name: str

    @classmethod
    def from_mongo(cls, doc) -> "SignedWaiverListItem":
        racer = getattr(doc, "racer", None)
        racer_name = None
        if racer:
            racer_name = getattr(racer, "full_name", None) or (
                f"{getattr(racer, 'first_name', '')} {getattr(racer, 'last_name', '')}".strip()
            )
        return cls(
            id=str(doc.id),
            event_id=doc.event_id,
            event_name=doc.event_name,
            racer_id=str(doc.racer.id) if doc.racer else "",
            racer_name=racer_name,
            racer_email=getattr(racer, "email", None) if racer else doc.authenticated_email,
            signed_at_utc=doc.signed_at_utc,
            waiver_version=doc.waiver_version,
            typed_legal_name=doc.typed_legal_name,
        )
