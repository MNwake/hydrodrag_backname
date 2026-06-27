"""
Backend Event Model for FastAPI
This file provides Pydantic models for the Event system.
"""

from datetime import datetime, timezone
from enum import StrEnum
from typing import Optional, List, Dict, Any

from pydantic import BaseModel, Field, computed_field, model_validator

from bson import ObjectId

from core.models.event import EventFormat, resolve_event_status
from server.base_models import MongoReadModel
from utils import utcnow


# ------------------------------------------------------------------
# Enums
# ------------------------------------------------------------------

class EventStatus(StrEnum):
    DRAFT = "draft"
    POSTED = "posted"
    COMPLETED = "completed"


LEGACY_STATUS_TO_EVENT_STATUS: dict[str, EventStatus] = {
    "upcoming": EventStatus.POSTED,
    "open": EventStatus.POSTED,
    "closed": EventStatus.POSTED,
    "past": EventStatus.COMPLETED,
}


def _apply_legacy_event_status(data: dict) -> dict:
    resolved = resolve_event_status(
        data.get("event_status"),
        data.get("registration_status"),
    )
    data["event_status"] = EventStatus(resolved)
    data.pop("registration_status", None)
    return data


# ------------------------------------------------------------------
# Embedded / Nested Models (READ)
# ------------------------------------------------------------------

class EventScheduleItem(BaseModel):
    id: str
    day: str
    start_time: Optional[datetime] = None
    end_time: Optional[datetime] = None
    description: str


class EventInfo(BaseModel):
    parking: Optional[str] = None
    tickets: Optional[str] = None
    food_and_drink: Optional[str] = None
    seating: Optional[str] = None
    additional_info: Dict[str, str] = Field(default_factory=dict)


class EventLocation(BaseModel):
    name: str
    address: Optional[str] = None
    city: Optional[str] = None
    state: Optional[str] = None
    zip_code: Optional[str] = None
    country: Optional[str] = None
    latitude: Optional[float] = None
    longitude: Optional[float] = None
    full_address: Optional[str] = None


class EventClass(BaseModel):
    key: str                    # stable identifier (e.g. "pro_stock")
    name: str                   # display name (e.g. "Pro Stock")
    price: float                # registration cost
    description: Optional[str] = None
    is_active: bool = True      # allow soft-disable without deleting


class EventRule(BaseModel):
    category: str
    description: str

# ------------------------------------------------------------------
# Create / Update Payloads
# ------------------------------------------------------------------

class EventCreate(BaseModel):
    name: str
    description: Optional[str] = None
    image_url: Optional[str] = None

    start_date: datetime
    end_date: Optional[datetime] = None
    published_at: Optional[datetime] = None
    completed_at: Optional[datetime] = None
    registration_open_date: Optional[datetime] = None
    registration_close_date: Optional[datetime] = None

    location: EventLocation
    schedule: List[EventScheduleItem]
    event_info: EventInfo

    event_status: EventStatus = EventStatus.DRAFT
    registration_status: EventStatus | str | None = None
    is_published: bool = False

    @model_validator(mode="before")
    @classmethod
    def map_legacy_status(cls, data: dict):
        if not isinstance(data, dict):
            return data
        return _apply_legacy_event_status(data)


class EventUpdate(BaseModel):
    name: Optional[str] = None
    description: Optional[str] = None
    image_url: Optional[str] = None

    start_date: Optional[datetime] = None
    end_date: Optional[datetime] = None
    registration_open_date: Optional[datetime] = None
    registration_close_date: Optional[datetime] = None

    location: Optional[EventLocation] = None
    schedule: Optional[List[EventScheduleItem]] = None
    event_info: Optional[EventInfo] = None

    classes: Optional[List[EventClass]] = None
    rules: Optional[List[EventRule]] = None

    format: Optional[EventFormat] = None   # 👈 🔥 THIS IS THE MISSING PIECE

    event_status: Optional[EventStatus] = None
    registration_status: EventStatus | str | None = None
    results_url: Optional[str] = None
    results: Optional[Dict[str, Any]] = None
    is_published: Optional[bool] = None

    @model_validator(mode="before")
    @classmethod
    def map_legacy_status(cls, data: dict):
        if not isinstance(data, dict):
            return data
        if data.get("event_status"):
            return data
        legacy = data.get("registration_status")
        if isinstance(legacy, str):
            data["event_status"] = LEGACY_STATUS_TO_EVENT_STATUS.get(legacy.lower())
        return data


# ------------------------------------------------------------------
# Read Model (API Response)
# ------------------------------------------------------------------

class EventBase(MongoReadModel):
    id: str

    created_at: datetime
    updated_at: datetime
    created_by: Optional[str] = None

    name: str
    description: Optional[str] = None
    image_url: Optional[str] = None
    image_updated_at: Optional[datetime] = None

    start_date: datetime
    end_date: Optional[datetime] = None
    registration_open_date: Optional[datetime] = None
    registration_close_date: Optional[datetime] = None

    location: EventLocation = None
    event_info: EventInfo = None
    format: Optional[EventFormat] = None

    schedule: List[EventScheduleItem] = Field(default_factory=list)
    classes: List[EventClass] = Field(default_factory=list)
    rules: List[EventRule] = Field(default_factory=list)

    event_status: EventStatus = EventStatus.DRAFT
    results_url: Optional[str] = None
    results: Dict[str, Any] = Field(default_factory=dict)

    is_published: bool

    @model_validator(mode="before")
    @classmethod
    def map_legacy_status(cls, data: dict):
        if not isinstance(data, dict):
            return data
        return _apply_legacy_event_status(data)

    @classmethod
    def from_mongo(cls, document):
        raw = document.to_mongo().to_dict()
        data = {}
        for key, value in raw.items():
            if key == "_id":
                data["id"] = str(value)
            elif isinstance(value, ObjectId):
                data[key] = str(value)
            else:
                data[key] = value
        return cls.model_validate(data)

    def _as_utc(self, dt: Optional[datetime]) -> Optional[datetime]:
        if dt is None:
            return None
        if dt.tzinfo is None:
            return dt.replace(tzinfo=timezone.utc)
        return dt

    @computed_field
    @property
    def ordered_schedule(self) -> list[EventScheduleItem]:
        if not self.schedule:
            return []

        def normalize_datetime(dt: Optional[datetime]) -> datetime:
            if dt is None:
                return datetime.max.replace(tzinfo=timezone.utc)
            if dt.tzinfo is None:
                return dt.replace(tzinfo=timezone.utc)
            return dt

        return sorted(
            self.schedule,
            key=lambda item: (
                item.day,
                normalize_datetime(item.start_time),
            ),
        )

    @computed_field
    @property
    def is_registration_open(self) -> bool:
        if self.event_status != EventStatus.POSTED:
            return False

        now = utcnow()

        open_date = self._as_utc(self.registration_open_date)
        close_date = self._as_utc(self.registration_close_date)

        return (
                (open_date is None or open_date <= now)
                and (close_date is None or close_date >= now)
        )

    @computed_field
    @property
    def registration_status(self) -> str:
        # Backward compatibility for legacy clients during migration.
        if self.event_status == EventStatus.COMPLETED:
            return "past"
        if self.event_status == EventStatus.DRAFT:
            return "upcoming"
        return "open" if self.is_registration_open else "closed"
# ------------------------------------------------------------------
# Response Wrappers
# ------------------------------------------------------------------

class EventListResponse(BaseModel):
    events: List[EventBase]
    total: int
    page: int
    page_size: int


class EventResponse(BaseModel):
    event: EventBase


class DuplicateEventRequest(BaseModel):
    name: str
    start_date: datetime
    end_date: Optional[datetime] = None