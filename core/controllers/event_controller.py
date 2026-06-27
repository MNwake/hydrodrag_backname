# core/controllers/event_controller.py
from pathlib import Path
from uuid import uuid4

from fastapi import UploadFile

from core.controllers import convert_embedded
from core.models.event import Event, EventLocation, EventInfo, EventScheduleItem, EventClass, EventRule, EventStatus
from core.models import build_default_event_classes, build_default_event_rules, build_default_event_schedule, build_default_event_info
from core.services.event_results import rebuild_event_results, rebuild_event_results_if_missing
from server.base_models.event import EventCreate, EventUpdate
from utils import utcnow


def _apply_lifecycle_side_effects(event: Event) -> None:
    status = event.event_status
    if status in (EventStatus.POSTED.value, EventStatus.COMPLETED.value):
        event.is_published = True
        if status == EventStatus.POSTED.value and event.published_at is None:
            event.published_at = utcnow()
        if status == EventStatus.COMPLETED.value and event.completed_at is None:
            event.completed_at = utcnow()
    elif status == EventStatus.DRAFT.value:
        event.is_published = False


class EventController:

    def __init__(self, event: Event):
        self.event = event

    @classmethod
    async def create_event(cls, payload: EventCreate, created_by: str | None = None) -> Event:
        data = payload.model_dump()

        for item in data.get("schedule", []):
            item["id"] = uuid4().hex


        event = Event(**data, created_by=created_by)
        _apply_lifecycle_side_effects(event)

        if not event.classes:
            event.classes = build_default_event_classes()

        if not event.rules:
            event.rules = build_default_event_rules()

        if not event.schedule:
            event.schedule = build_default_event_schedule(event.start_date)

        if not event.event_info:
            event.event_info = build_default_event_info()

        event.save()
        return event

    async def update_event(self, payload: EventUpdate) -> Event:
        data = payload.model_dump(exclude_unset=True)
        if "location" in data:
            data["location"] = convert_embedded(EventLocation, data["location"])

        if "event_info" in data:
            data["event_info"] = convert_embedded(EventInfo, data["event_info"])

        if "schedule" in data:
            data["schedule"] = convert_embedded(EventScheduleItem, data["schedule"])

        if "classes" in data:
            data["classes"] = convert_embedded(EventClass, data["classes"])

        if "rules" in data:
            data["rules"] = convert_embedded(EventRule, data["rules"])

        for field, value in data.items():
            setattr(self.event, field, value)

        _apply_lifecycle_side_effects(self.event)
        self.event.save()
        return self.event

    async def delete_event(self) -> None:
        self.event.delete()

    async def update_event_image(self, file: UploadFile) -> Event:
        event_dir = Path(f"assets/events/{self.event.id}")
        event_dir.mkdir(parents=True, exist_ok=True)

        ext = Path(file.filename).suffix.lower() or ".jpg"
        file_path = event_dir / f"banner{ext}"

        contents = await file.read()
        file_path.write_bytes(contents)

        self.event.image_url = f"/assets/events/{self.event.id}/banner{ext}"
        self.event.image_updated_at = utcnow()
        self.event.save()

        return self.event

    async def mark_event_complete(self) -> Event:
        if self.event.event_status == EventStatus.COMPLETED.value:
            # Idempotent behavior: do not rewrite historical snapshots if they exist.
            if rebuild_event_results_if_missing(self.event):
                self.event.save()
            return self.event

        self.event.event_status = EventStatus.COMPLETED.value
        _apply_lifecycle_side_effects(self.event)
        self.event.save()
        rebuild_event_results(self.event)
        return self.event

    @staticmethod
    def _copy_config_data(source: Event) -> dict:
        doc = source.to_mongo().to_dict()
        for key in ("_id", "id", "created_at", "updated_at"):
            doc.pop(key, None)

        # Runtime/transactional fields are intentionally excluded.
        doc.pop("results", None)
        doc.pop("results_url", None)
        doc.pop("image_updated_at", None)
        doc.pop("published_at", None)
        doc.pop("completed_at", None)

        # Ensure fresh lifecycle/publication defaults.
        doc["event_status"] = EventStatus.DRAFT.value
        doc["is_published"] = False
        doc["published_at"] = None
        doc["completed_at"] = None
        return doc

    @classmethod
    async def duplicate_event(
        cls,
        source_event: Event,
        *,
        new_name: str,
        start_date,
        end_date=None,
        created_by: str | None = None,
    ) -> Event:
        data = cls._copy_config_data(source_event)
        data["name"] = new_name
        data["start_date"] = start_date
        data["end_date"] = end_date
        data["created_by"] = created_by

        # Regenerate schedule entry IDs.
        for item in data.get("schedule", []) or []:
            item["id"] = uuid4().hex

        event = Event(**data)
        event.save()
        return event

    async def export_class_pdf(self, class_key):
        pass