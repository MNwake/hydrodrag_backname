from pathlib import Path
from datetime import date, datetime
from typing import Optional

from fastapi import APIRouter, HTTPException, Depends
from pydantic import BaseModel, EmailStr
from starlette.responses import FileResponse

from core.models.racer import Racer
from core.models.pwc import PWC
from server.base_models.racer import RacerBase
from utils.dependencies import require_admin_key

router = APIRouter(tags=["Admin Racers"],
                   dependencies=[Depends(require_admin_key)],
                   prefix='/racers'
                   )


class RacerPwcRow(BaseModel):
    id: str
    make: str
    model: str
    is_primary: bool


class AdminPwcCreate(BaseModel):
    make: str
    model: str
    year: Optional[int] = None
    engine_size: Optional[str] = None
    engine_class: Optional[str] = None
    color: Optional[str] = None
    registration_number: Optional[str] = None
    serial_number: Optional[str] = None
    is_primary: bool = False


class AdminRacerCreate(BaseModel):
    """
    Admin-only racer creation payload.

    Core `Racer` model only requires `email`; everything else is optional.
    """

    email: EmailStr

    first_name: Optional[str] = None
    last_name: Optional[str] = None
    date_of_birth: Optional[date] = None
    gender: Optional[str] = None
    nationality: Optional[str] = None

    phone: Optional[str] = None
    emergency_contact_name: Optional[str] = None
    emergency_contact_phone: Optional[str] = None

    street: Optional[str] = None
    city: Optional[str] = None
    state_province: Optional[str] = None
    country: Optional[str] = None
    zip_postal_code: Optional[str] = None

    bio: Optional[str] = None
    sponsors: Optional[list[str]] = None
    membership_number: Optional[str] = None


class AdminRacerUpdate(BaseModel):
    """Admin PATCH payload — all fields optional; send only fields to update."""

    email: Optional[EmailStr] = None
    first_name: Optional[str] = None
    last_name: Optional[str] = None
    date_of_birth: Optional[date] = None
    gender: Optional[str] = None
    nationality: Optional[str] = None

    phone: Optional[str] = None
    emergency_contact_name: Optional[str] = None
    emergency_contact_phone: Optional[str] = None

    street: Optional[str] = None
    city: Optional[str] = None
    state_province: Optional[str] = None
    country: Optional[str] = None
    zip_postal_code: Optional[str] = None

    organization: Optional[str] = None
    class_category: Optional[str] = None

    bio: Optional[str] = None
    sponsors: Optional[list[str]] = None
    pwc_id: Optional[list[str]] = None

    membership_number: Optional[str] = None
    membership_purchased_at: Optional[datetime] = None

    profile_image_path: Optional[str] = None
    banner_image_path: Optional[str] = None
    profile_image_updated_at: Optional[datetime] = None
    banner_image_updated_at: Optional[datetime] = None

    waiver_paths: Optional[list[str]] = None
    waiver_signed_at: Optional[datetime] = None


LIST_MONGO_FIELDS = frozenset({"sponsors", "pwc_id", "waiver_paths"})


def _normalize_admin_racer_update(data: dict) -> dict[str, object]:
    out: dict[str, object] = {}
    for k, v_parsed in data.items():
        if v_parsed is None:
            out[k] = None
            continue
        if isinstance(v_parsed, str):
            vv = v_parsed.strip()
            out[k] = None if vv == "" else vv
            continue
        if isinstance(v_parsed, list):
            if k in LIST_MONGO_FIELDS:
                cleaned = [
                    x.strip()
                    for x in v_parsed
                    if isinstance(x, str) and x.strip()
                ]
                out[k] = cleaned
            else:
                out[k] = v_parsed
            continue
        out[k] = v_parsed
    return out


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


@router.get("/{racer_id}/pwcs", response_model=list[RacerPwcRow])
async def admin_list_racer_pwcs(racer_id: str):
    racer = Racer.objects(id=racer_id).first()
    if not racer:
        raise HTTPException(404, "Racer not found")

    pwcs = PWC.objects(racer=racer).order_by("-is_primary", "make", "model")
    return [
        RacerPwcRow(
            id=str(p.id),
            make=p.make,
            model=p.model,
            is_primary=bool(p.is_primary),
        )
        for p in pwcs
    ]


@router.post("/{racer_id}/pwcs", response_model=RacerPwcRow)
async def admin_create_racer_pwc(racer_id: str, payload: AdminPwcCreate):
    racer = Racer.objects(id=racer_id).first()
    if not racer:
        raise HTTPException(404, "Racer not found")

    make = (payload.make or "").strip()
    model = (payload.model or "").strip()
    if not make or not model:
        raise HTTPException(400, "Make and model are required")

    if payload.is_primary:
        PWC.objects(racer=racer, is_primary=True).update(is_primary=False)

    pwc = PWC(
        racer=racer,
        make=make,
        model=model,
        year=payload.year,
        engine_size=(payload.engine_size or "").strip() or None,
        engine_class=(payload.engine_class or "").strip() or None,
        color=(payload.color or "").strip() or None,
        registration_number=(payload.registration_number or "").strip() or None,
        serial_number=(payload.serial_number or "").strip() or None,
        is_primary=bool(payload.is_primary),
    )
    pwc.save()
    return RacerPwcRow(
        id=str(pwc.id),
        make=pwc.make,
        model=pwc.model,
        is_primary=bool(pwc.is_primary),
    )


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


@router.post("", response_model=RacerBase)
async def admin_create_racer(payload: AdminRacerCreate):
    # Normalize strings and omit empty values so Mongoengine doesn't store ''.
    data = payload.model_dump(exclude_unset=True)
    normalized: dict[str, object] = {}

    for k, v in data.items():
        if isinstance(v, str):
            vv = v.strip()
            if vv == "":
                continue
            normalized[k] = vv
        elif v is not None:
            normalized[k] = v

    existing = Racer.objects(email=str(normalized["email"])).first()
    if existing:
        for k, v in normalized.items():
            setattr(existing, k, v)
        existing.save()
        return RacerBase.from_mongo(existing)

    racer = Racer(**normalized)
    racer.save()
    return RacerBase.from_mongo(racer)


@router.patch("/{racer_id}", response_model=RacerBase)
async def admin_update_racer(racer_id: str, payload: AdminRacerUpdate):
    racer = Racer.objects(id=racer_id).first()
    if not racer:
        raise HTTPException(404, "Racer not found")

    raw = payload.model_dump(exclude_unset=True)
    if not raw:
        return RacerBase.from_mongo(racer)

    normalized = _normalize_admin_racer_update(raw)

    if "email" in normalized:
        new_email = normalized["email"]
        if new_email is None:
            raise HTTPException(400, "Email cannot be empty")
        other = Racer.objects(email=str(new_email)).first()
        if other and str(other.id) != str(racer.id):
            raise HTTPException(409, "Email already in use")

    for k, v in normalized.items():
        if k in LIST_MONGO_FIELDS and v is None:
            setattr(racer, k, [])
        else:
            setattr(racer, k, v)

    racer.save()
    return RacerBase.from_mongo(racer)