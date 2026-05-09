from fastapi import APIRouter, HTTPException, Depends

from core.models.event import Event
from core.models.pwc import PWC
from core.models.racer import Racer
from core.models.registration import EventRegistration
from core.controllers.registration_controller import EventRegistrationController

from server.base_models.registration import (
    EventRegistrationAdminBase,
    EventRegistrationAdminUpdate,
)
from utils.dependencies import require_admin_key

router = APIRouter(tags=["Admin Registrations"],
                   dependencies=[Depends(require_admin_key)],
                   prefix='/registrations'
                   )


@router.get(
    "/event/{event_id}/registrations",
    response_model=list[EventRegistrationAdminBase],
)
async def admin_get_event_registrations(event_id: str):
    event = Event.objects(id=event_id).first()
    if not event:
        raise HTTPException(404, "Event not found")

    controller = EventRegistrationController(event=event)
    regs = await controller.get_registrations_for_event()

    return [EventRegistrationAdminBase.from_mongo(r) for r in regs]


@router.get(
    "/racer/{racer_id}",
    response_model=list[EventRegistrationAdminBase],
)
async def admin_get_registrations_by_racer(racer_id: str):
    racer = Racer.objects(id=racer_id).first()
    if not racer:
        raise HTTPException(404, "Racer not found")

    controller = EventRegistrationController(racer=racer)
    regs = await controller.get_registrations_for_racer()

    return [EventRegistrationAdminBase.from_mongo(r) for r in regs]


@router.get(
    "/{registration_id}",
    response_model=EventRegistrationAdminBase,
)
async def admin_get_registration_by_id(registration_id: str):
    reg = EventRegistration.objects(id=registration_id).first()
    if not reg:
        raise HTTPException(404, "Registration not found")

    return EventRegistrationAdminBase.from_mongo(reg)


@router.patch(
    "/{registration_id}",
    response_model=EventRegistrationAdminBase,
)
async def admin_patch_registration(
    registration_id: str,
    payload: EventRegistrationAdminUpdate,
):
    reg = EventRegistration.objects(id=registration_id).first()
    if not reg:
        raise HTTPException(404, "Registration not found")

    if payload.losses is not None:
        reg.losses = max(0, int(payload.losses))

    if payload.is_paid is not None:
        reg.is_paid = bool(payload.is_paid)
        if getattr(reg, "payment", None):
            reg.payment.is_captured = bool(payload.is_paid)
            reg.payment.save()

    if payload.top_speed is not None:
        reg.top_speed = float(payload.top_speed)

    if payload.speed_updated_at is not None:
        reg.speed_updated_at = payload.speed_updated_at

    # Legacy: only use when `is_paid` was not sent (e.g. API clients).
    if (
        payload.payment_is_captured is not None
        and payload.is_paid is None
    ):
        if not getattr(reg, "payment", None):
            raise HTTPException(400, "No payment linked for this registration")

        reg.payment.is_captured = bool(payload.payment_is_captured)
        reg.payment.save()
        reg.is_paid = bool(payload.payment_is_captured)

    if payload.event_id is not None or payload.class_key is not None:
        target_event = reg.event
        if payload.event_id is not None:
            ev = Event.objects(id=payload.event_id).first()
            if not ev:
                raise HTTPException(404, "Event not found")
            target_event = ev

        target_class_key = (
            payload.class_key if payload.class_key is not None else reg.class_key
        )
        event_class = next(
            (
                c
                for c in target_event.classes
                if c.key == target_class_key and getattr(c, "is_active", True)
            ),
            None,
        )
        if not event_class:
            raise HTTPException(
                400, "Invalid or inactive class for the selected event"
            )

        dup = EventRegistration.objects(
            event=target_event,
            racer=reg.racer,
            class_key=target_class_key,
            id__ne=reg.id,
        ).first()
        if dup:
            raise HTTPException(
                400,
                "Racer already has a registration for this class in that event",
            )

        reg.event = target_event
        reg.class_key = event_class.key
        reg.class_name = event_class.name
        reg.price = float(event_class.price)

    if payload.pwc_id is not None:
        pwc = PWC.objects(id=payload.pwc_id, racer=reg.racer).first()
        if not pwc:
            raise HTTPException(
                400, "PWC not found or does not belong to this racer"
            )
        reg.pwc_identifier = str(pwc.id)
    elif payload.pwc_identifier is not None:
        v = (payload.pwc_identifier or "").strip()
        if v:
            reg.pwc_identifier = v

    reg.save()
    return EventRegistrationAdminBase.from_mongo(reg)