from pydantic import BaseModel

from core.models.event_result import EventResult as EventResultDocument
from mongoengine.errors import DoesNotExist, FieldDoesNotExist


class EventResultItem(BaseModel):
    racer_id: str
    racer_name: str
    profile_image_path: str | None = None
    class_key: str
    class_name: str
    pwc_identifier: str | None = None
    placement: int
    wins: int = 0
    losses: int = 0
    rounds_completed: int = 0
    top_speed: float = 0

    @classmethod
    def from_mongo(cls, result: EventResultDocument) -> "EventResultItem":
        racer_name = "Racer"
        profile_image_path = None
        racer_id = ""
        racer_ref = result._data.get("racer")
        if racer_ref is not None:
            racer_id = str(getattr(racer_ref, "id", racer_ref))
        try:
            racer = result.racer
        except (DoesNotExist, FieldDoesNotExist):
            racer = None
        if racer:
            racer_id = str(racer.id)
            full = f"{racer.first_name or ''} {racer.last_name or ''}".strip()
            if full:
                racer_name = full
            profile_image_path = racer.profile_image_path

        return cls(
            racer_id=racer_id,
            racer_name=racer_name,
            profile_image_path=profile_image_path,
            class_key=result.class_key,
            class_name=result.class_name,
            pwc_identifier=result.pwc_identifier,
            placement=int(result.placement),
            wins=int(result.wins or 0),
            losses=int(result.losses or 0),
            rounds_completed=int(result.rounds_completed or 0),
            top_speed=float(result.top_speed or 0),
        )


class EventResultsResponse(BaseModel):
    event_id: str
    format: str | None = None
    results: list[EventResultItem]
