from typing import List, Optional

from fastapi import APIRouter, HTTPException, Depends, Query
from pydantic import BaseModel, Field

from core.models.event import Event
from core.models.paypal import PayPalCheckout
from core.models.racer import Racer
from core.models.registration import EventRegistration
from core.controllers.registration_controller import EventRegistrationController

from core.services.admin_registration_service import create_admin_registrations
from core.services.admin_registration_delete_service import delete_event_registration
from core.services.racer_pwc_assignment import assign_racer_pwc_for_event, sync_event_registrations_pwc
from core.services.racer_pwc_resolver import resolve_racer_pwc_identifier
from core.services.admin_registration_checkout_service import (
    AdminRegistrationCheckoutService,
)
from core.services.paypal_checkout_reconciliation_service import (
    is_actionable_pending_checkout,
)
from core.services.admin_registration_transfer_service import (
    transfer_event_registration,
)
from core.services.racer_qr_service import (
    regenerate_qr_code,
    send_racer_qr_email,
)
from core.services.waiver_service import registration_is_eligible
from server.base_models.registration import (
    AdminCreateRegistrationRequest,
    AdminTransferRegistrationRequest,
    EventRegistrationAdminBase,
    EventRegistrationAdminUpdate,
)
from utils.dependencies import require_admin_key, settings
from utils.mongo_query import first_with_related
from utils.paypal_service import PayPalService

router = APIRouter(tags=["Admin Registrations"],
                   dependencies=[Depends(require_admin_key)],
                   prefix='/registrations'
                   )


def _ensure_event_mutable(event: Event) -> None:
    if getattr(event, "event_status", None) == "completed":
        raise HTTPException(409, "Completed events are read-only")


class AdminRegistrationPayPalCreate(BaseModel):
    event_id: str
    racer_id: str
    pwc_id: str
    class_keys: List[str] = Field(min_length=1)
    promo_code: Optional[str] = None


class AdminRegistrationPayPalResponse(BaseModel):
    paypal_order_id: str
    approval_url: str
    amount: float
    free_checkout: bool = False
    registration_ids: List[str] = Field(default_factory=list)


class AdminRegistrationPayPalCapture(BaseModel):
    paypal_order_id: str = Field(min_length=1)


class AdminRegistrationPayPalCaptureResponse(BaseModel):
    status: str
    paypal_order_id: str
    registration_ids: List[str] = Field(default_factory=list)


class AdminRegistrationPayPalPending(BaseModel):
    paypal_order_id: str
    event_id: str | None = None
    event_name: str | None = None
    racer_id: str | None = None
    racer_name: str | None = None
    class_keys: List[str] = Field(default_factory=list)
    amount: float
    created_at: str | None = None


@router.post(
    "/paypal/checkout/create",
    response_model=AdminRegistrationPayPalResponse,
)
async def admin_create_registration_paypal_checkout(
    payload: AdminRegistrationPayPalCreate,
):
    try:
        result = await AdminRegistrationCheckoutService.create_checkout(
            event_id=payload.event_id,
            racer_id=payload.racer_id,
            pwc_id=payload.pwc_id,
            class_keys=payload.class_keys,
            promo_code=payload.promo_code,
            return_url=f"{settings.api_base_url}/paypal/admin-registration-success",
            cancel_url=f"{settings.api_base_url}/paypal/cancel",
            paypal_service=PayPalService(),
        )
    except ValueError as exc:
        msg = str(exc)
        if msg in ("Event not found", "Racer not found"):
            raise HTTPException(404, msg) from exc
        raise HTTPException(400, msg) from exc

    return AdminRegistrationPayPalResponse(
        paypal_order_id=result["paypal_order_id"],
        approval_url=result.get("approval_url") or "",
        amount=float(result.get("amount") or 0),
        free_checkout=bool(result.get("free_checkout")),
        registration_ids=result.get("registrations") or [],
    )


@router.get(
    "/paypal/pending",
    response_model=list[AdminRegistrationPayPalPending],
)
async def admin_list_pending_registration_checkouts(
    event_id: str | None = Query(None),
):
    qs = PayPalCheckout.objects(
        checkout_type="admin_registration",
        is_captured=False,
    )
    if event_id:
        qs = qs.filter(event=event_id)

    rows: list[AdminRegistrationPayPalPending] = []
    for c in qs.order_by("-created_at"):
        if not is_actionable_pending_checkout(c):
            continue
        racer = getattr(c, "racer", None)
        event = getattr(c, "event", None)
        racer_name = None
        if racer:
            racer_name = (
                getattr(racer, "full_name", None)
                or f"{getattr(racer, 'first_name', '') or ''} {getattr(racer, 'last_name', '') or ''}".strip()
                or getattr(racer, "email", None)
            )
        rows.append(
            AdminRegistrationPayPalPending(
                paypal_order_id=c.paypal_order_id,
                event_id=str(event.id) if event else None,
                event_name=event.name if event else None,
                racer_id=str(racer.id) if racer else None,
                racer_name=racer_name,
                class_keys=list((c.class_entries or {}).keys()),
                amount=float(c.total_amount or 0),
                created_at=c.created_at.isoformat() if c.created_at else None,
            )
        )
    return rows


@router.post(
    "/paypal/checkout/capture",
    response_model=AdminRegistrationPayPalCaptureResponse,
)
async def admin_capture_registration_paypal_checkout(
    payload: AdminRegistrationPayPalCapture,
):
    try:
        result = await AdminRegistrationCheckoutService.capture_checkout(
            paypal_order_id=payload.paypal_order_id,
            paypal_service=PayPalService(),
        )
    except ValueError as exc:
        msg = str(exc)
        if msg == "Admin registration checkout not found":
            raise HTTPException(404, msg) from exc
        if msg == "Checkout is currently being processed":
            raise HTTPException(409, msg) from exc
        raise HTTPException(400, msg) from exc

    return AdminRegistrationPayPalCaptureResponse(
        status=result["status"],
        paypal_order_id=result["paypal_order_id"],
        registration_ids=result.get("registration_ids") or [],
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
    _ensure_event_mutable(reg.event)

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
        try:
            ident = resolve_racer_pwc_identifier(reg.racer, payload.pwc_id)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        reg.pwc_identifier = ident
        sync_event_registrations_pwc(reg.racer, reg.event, ident)
    elif payload.pwc_identifier is not None:
        try:
            v = assign_racer_pwc_for_event(reg.racer, reg.event, payload.pwc_identifier)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        reg.pwc_identifier = v

    reg.save()
    return EventRegistrationAdminBase.from_mongo(reg)


@router.delete("/{registration_id}", status_code=204)
async def admin_delete_registration(registration_id: str):
    reg = EventRegistration.objects(id=registration_id).first()
    if not reg:
        raise HTTPException(404, "Registration not found")
    _ensure_event_mutable(reg.event)

    await delete_event_registration(reg)


@router.post("/create", response_model=list[EventRegistrationAdminBase])
async def admin_create_registration(payload: AdminCreateRegistrationRequest):
    event = Event.objects(id=payload.event_id).first()
    if not event:
        raise HTTPException(404, "Event not found")
    _ensure_event_mutable(event)
    racer = Racer.objects(id=payload.racer_id).first()
    if not racer:
        raise HTTPException(404, "Racer not found")
    try:
        pwc_identifier = resolve_racer_pwc_identifier(racer, payload.pwc_id)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc

    regs, _checkout = await create_admin_registrations(
        event=event,
        racer=racer,
        pwc_identifier=pwc_identifier,
        class_keys=payload.class_keys,
        payment_method=payload.payment_method,
        mark_paid=payload.mark_paid,
        promo_code=payload.promo_code,
        notes=payload.notes,
    )
    if payload.send_qr_email:
        for reg in regs:
            await send_racer_qr_email(reg, settings=settings)
    return [EventRegistrationAdminBase.from_mongo(r) for r in regs]


@router.post(
    "/{registration_id}/transfer",
    response_model=EventRegistrationAdminBase,
)
async def admin_transfer_registration(
    registration_id: str,
    payload: AdminTransferRegistrationRequest,
):
    reg = EventRegistration.objects(id=registration_id).first()
    if not reg:
        raise HTTPException(404, "Registration not found")
    _ensure_event_mutable(reg.event)

    try:
        reg = transfer_event_registration(
            reg,
            target_racer_id=payload.racer_id,
            pwc_id=payload.pwc_id,
            event_id=payload.event_id,
            class_key=payload.class_key,
        )
    except ValueError as exc:
        msg = str(exc)
        if msg in ("Racer not found", "Event not found"):
            raise HTTPException(404, msg) from exc
        raise HTTPException(400, msg) from exc

    if payload.send_qr_email:
        await send_racer_qr_email(reg, settings=settings)

    return EventRegistrationAdminBase.from_mongo(reg)


@router.post("/{registration_id}/resend-qr")
async def admin_resend_racer_qr(registration_id: str):
    reg = first_with_related(EventRegistration.objects(id=registration_id))
    if not reg:
        raise HTTPException(404, "Registration not found")
    if not registration_is_eligible(reg):
        raise HTTPException(
            400,
            "Registration is not eligible for QR (requires payment and signed event waiver)",
        )
    sent = await send_racer_qr_email(reg, settings=settings, for_resend=True)
    if not sent:
        raise HTTPException(400, "Could not send QR email (missing racer email?)")
    return {"ok": True, "qr_code": reg.qr_code}


@router.post("/{registration_id}/regenerate-qr")
async def admin_regenerate_racer_qr(registration_id: str):
    reg = first_with_related(EventRegistration.objects(id=registration_id))
    if not reg:
        raise HTTPException(404, "Registration not found")
    if not registration_is_eligible(reg):
        raise HTTPException(
            400,
            "Registration is not eligible for QR (requires payment and signed event waiver)",
        )
    code = regenerate_qr_code(reg)
    sent = await send_racer_qr_email(reg, settings=settings, for_resend=False)
    return {"ok": True, "qr_code": code, "email_sent": sent}