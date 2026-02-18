from pathlib import Path

from fastapi import APIRouter, HTTPException, Depends
from starlette.responses import FileResponse

from core.models.racer import Racer
from server.base_models.racer import RacerBase
from utils.dependencies import require_admin_key

router = APIRouter(tags=["Admin Racers"],
                   dependencies=[Depends(require_admin_key)],
                   prefix='/racers'
                   )


@router.get("/all", response_model=list[RacerBase])
async def admin_get_all_racers():
    racers = Racer.objects().all()
    return [RacerBase.from_mongo(r) for r in racers]


@router.get("/{racer_id}", response_model=RacerBase)
async def admin_get_racer(racer_id: str):
    racer = Racer.objects(id=racer_id).first()
    if not racer:
        raise HTTPException(404, "Racer not found")
    return RacerBase.from_mongo(racer)



@router.get("/{racer_id}/waiver")
async def admin_get_racer_waiver(
    racer_id: str,
    index: int = 0
):
    racer = Racer.objects(id=racer_id).first()
    if not racer:
        raise HTTPException(404, "Racer not found")

    if not racer.waiver_paths:
        raise HTTPException(404, "No waivers found")

    if index < 0 or index >= len(racer.waiver_paths):
        raise HTTPException(400, "Invalid waiver index")

    waiver_path = racer.waiver_paths[index]

    # Remove leading slash if present
    file_path = Path(waiver_path.lstrip("/"))

    if not file_path.exists():
        raise HTTPException(404, "Waiver file not found on disk")

    return FileResponse(
        path=str(file_path),
        media_type="application/pdf",
        filename=file_path.name,
    )