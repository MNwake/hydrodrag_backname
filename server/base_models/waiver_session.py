"""Pydantic schemas for temporary waiver sessions."""

from datetime import datetime
from typing import Optional

from pydantic import BaseModel

from server.base_models import MongoReadModel


class WaiverSessionStatusResponse(BaseModel):
    has_signed_waiver: bool
    signed_waiver_id: Optional[str] = None
    active_session_id: Optional[str] = None


class WaiverSessionDetail(BaseModel):
    session_id: str
    event_id: str
    event_name: str
    event_start_date: datetime
    event_end_date: Optional[datetime] = None
    venue_name: Optional[str] = None
    venue_address: Optional[str] = None
    waiver_text: str
    waiver_version: int
    government_id_type: Optional[str] = None
    government_id_front_uploaded: bool = False
    government_id_back_uploaded: bool = False
    selfie_uploaded: bool = False
    expires_at: datetime


class WaiverSessionCreateResponse(BaseModel):
    session_id: str
    expires_at: datetime


class EventManualWaiverItem(BaseModel):
    event_id: str
    event_name: str
    event_start_date: datetime
    event_end_date: Optional[datetime] = None
    event_status: str
    has_signed_waiver: bool
    signed_waiver_id: Optional[str] = None
    active_session_id: Optional[str] = None


class WaiverSessionListItem(MongoReadModel):
    id: str
    event_id: str
    event_name: str
    racer_id: str
    status: str
    expires_at: datetime
    created_at: datetime
    government_id_type: Optional[str] = None
    government_id_front_uploaded: bool = False
    government_id_back_uploaded: bool = False
    selfie_uploaded: bool = False

    @classmethod
    def from_mongo(cls, doc) -> "WaiverSessionListItem":
        event = getattr(doc, "event", None)
        racer = getattr(doc, "racer", None)
        return cls(
            id=str(doc.id),
            event_id=str(event.id) if event else "",
            event_name=getattr(event, "name", "") if event else "",
            racer_id=str(racer.id) if racer else "",
            status=doc.status,
            expires_at=doc.expires_at,
            created_at=doc.created_at,
            government_id_type=doc.government_id_type,
            government_id_front_uploaded=bool(doc.government_id_front_uploaded),
            government_id_back_uploaded=bool(doc.government_id_back_uploaded),
            selfie_uploaded=bool(doc.selfie_uploaded),
        )


class WaiverSessionAdminDetail(WaiverSessionListItem):
    updated_at: datetime
    has_government_id_front: bool = False
    has_government_id_back: bool = False
    has_selfie: bool = False

    @classmethod
    def from_mongo(cls, doc) -> "WaiverSessionAdminDetail":
        base = WaiverSessionListItem.from_mongo(doc)
        return cls(
            **base.model_dump(),
            updated_at=doc.updated_at,
            has_government_id_front=bool(doc.government_id_front_key),
            has_government_id_back=bool(doc.government_id_back_key),
            has_selfie=bool(doc.selfie_key),
        )
