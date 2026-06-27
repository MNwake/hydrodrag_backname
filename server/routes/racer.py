from fastapi import APIRouter, HTTPException

from core.controllers.racer_controller import RacerController
from core.models.event import EventStatus
from core.models.event_result import EventResult
from core.models.pwc import PWC
from core.models.racer import Racer
from server.base_models.pwc import PWCPublic
from server.base_models.racer import RacerCreate, RacerBase, RacerUpdate
from server.base_models.racer_history import RacerHistoryItem, RacerCareerStats

router = APIRouter(prefix="/racers", tags=["Racer"])


@router.post("/", response_model=RacerBase)
async def create_racer(payload: RacerCreate):
    racer = await RacerController.create_racer(payload)
    return RacerBase.from_mongo(racer)


@router.patch("/{racer_id}", response_model=RacerBase)
async def update_racer(
    racer_id: str,
    payload: RacerUpdate,
):
    racer = Racer.objects(id=racer_id).first()
    if not racer:
        raise HTTPException(status_code=404, detail="Racer not found")

    controller = RacerController(model=racer)
    updated = await controller.update_racer(payload)
    return RacerBase.from_mongo(updated)


@router.get("/all", response_model=list[RacerBase])
async def get_racers():
    racers = Racer.objects().all()
    return [RacerBase.from_mongo(racer) for racer in racers]


@router.get("/{racer_id}", response_model=RacerBase)
async def get_racer_by_id(racer_id: str):
    racer = Racer.objects(id=racer_id).first()
    if not racer:
        raise HTTPException(status_code=404, detail="Racer not found")

    return RacerBase.from_mongo(racer)


@router.get("/{racer_id}/history", response_model=list[RacerHistoryItem])
async def get_racer_history(racer_id: str):
    racer = Racer.objects(id=racer_id).first()
    if not racer:
        raise HTTPException(status_code=404, detail="Racer not found")

    results = list(
        EventResult.objects(racer=racer).order_by("-created_at")
    )
    payload: list[RacerHistoryItem] = []
    for result in results:
        event = result.event
        if not event or getattr(event, "event_status", None) != EventStatus.COMPLETED.value:
            continue
        payload.append(
            RacerHistoryItem(
                event_id=str(event.id),
                event_name=event.name,
                event_date=event.start_date,
                class_key=result.class_key,
                class_name=result.class_name,
                pwc_number=result.pwc_identifier,
                placement=result.placement,
                wins=result.wins,
                losses=result.losses,
            )
        )
    return payload


@router.get("/{racer_id}/career-stats", response_model=RacerCareerStats)
async def get_racer_career_stats(racer_id: str):
    racer = Racer.objects(id=racer_id).first()
    if not racer:
        raise HTTPException(status_code=404, detail="Racer not found")

    results = EventResult.objects(racer=racer).select_related()
    placements: list[int] = []
    events = set()
    wins = 0
    losses = 0
    total_races = 0
    podiums = 0

    for result in results:
        event = result.event
        if not event or getattr(event, "event_status", None) != EventStatus.COMPLETED.value:
            continue
        events.add(str(event.id))
        placements.append(int(result.placement))
        wins += int(result.wins or 0)
        losses += int(result.losses or 0)
        total_races += int(result.wins or 0) + int(result.losses or 0)
        if int(result.placement or 9999) <= 3:
            podiums += 1

    total_decisions = wins + losses
    avg = (sum(placements) / len(placements)) if placements else None
    return RacerCareerStats(
        events_attended=len(events),
        total_races=total_races,
        wins=wins,
        losses=losses,
        win_percentage=round((wins / total_decisions) * 100, 2) if total_decisions else 0.0,
        podium_finishes=podiums,
        best_finish=min(placements) if placements else None,
        average_finish=round(avg, 2) if avg is not None else None,
    )
