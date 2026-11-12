"""Mobile payment routes — replaces legacy /paypal mobile checkout endpoints."""

from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, HTTPException
from starlette import status

from core.models.event import Event
from core.models.racer import Racer
from core.services.mobile_payment_orchestrator import MobilePaymentOrchestrator
from server.base_models.mobile_payment import (
    MobileApproveResponse,
    MobileQuoteRequest,
    MobileRegistrationStartRequest,
    MobileSpectatorStartRequest,
    MobileStartResponse,
    MobileStatusResponse,
)
from utils.dependencies import get_optional_current_racer, settings
from utils.paypal_service import PayPalService

router = APIRouter(prefix="/mobile/payments", tags=["Mobile Payments"])
logger = logging.getLogger(__name__)


@router.post("/quote")
async def quote_payment(payload: MobileQuoteRequest):
    payment_type = payload.payment_type
    try:
        if payment_type == "registration":
            if not payload.event_id:
                raise HTTPException(400, "event_id is required")
            if not payload.class_entries:
                raise HTTPException(400, "class_entries are required")
            event = Event.objects(id=payload.event_id).first()
            if not event:
                raise HTTPException(404, "Event not found")
            return MobilePaymentOrchestrator.quote_registration(
                event=event,
                class_entries_map={c.class_key: c.pwc_id for c in payload.class_entries},
                spectator_single_day_passes=payload.spectator_single_day_passes,
                spectator_weekend_passes=payload.spectator_weekend_passes,
                purchase_ihra_membership=payload.purchase_ihra_membership,
                promo_code=payload.promo_code,
                promo_codes=payload.promo_codes,
            )
        if payment_type == "spectator":
            return MobilePaymentOrchestrator.quote_spectator(
                spectator_single_day_passes=payload.spectator_single_day_passes,
                spectator_weekend_passes=payload.spectator_weekend_passes,
            )
        raise HTTPException(400, f"Unsupported payment_type: {payment_type}")
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc


@router.post("/start")
async def start_payment(
    payload: dict,
    racer: Racer | None = Depends(get_optional_current_racer),
):
    payment_type = payload.get("payment_type")
    if payment_type == "registration":
        if racer is None:
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Authentication required")
        reg_payload = MobileRegistrationStartRequest.model_validate(payload)
        event = Event.objects(id=reg_payload.event_id).first()
        if not event:
            raise HTTPException(404, "Event not found")
        try:
            result = await MobilePaymentOrchestrator.start_registration(
                event=event,
                racer=racer,
                class_entries_map={
                    c.class_key: c.pwc_id for c in reg_payload.class_entries
                },
                spectator_single_day_passes=reg_payload.spectator_single_day_passes,
                spectator_weekend_passes=reg_payload.spectator_weekend_passes,
                purchase_ihra_membership=reg_payload.purchase_ihra_membership,
                promo_code=reg_payload.promo_code,
                promo_codes=reg_payload.promo_codes,
                paypal_service=PayPalService(),
            )
            return MobileStartResponse.model_validate(result)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc

    if payment_type == "spectator":
        spec_payload = MobileSpectatorStartRequest.model_validate(payload)
        try:
            result = await MobilePaymentOrchestrator.start_spectator(
                purchaser_name=spec_payload.purchaser_name,
                purchaser_phone=spec_payload.purchaser_phone,
                purchaser_email=str(spec_payload.purchaser_email),
                purchaser_zip=spec_payload.purchaser_zip,
                spectator_single_day_passes=spec_payload.spectator_single_day_passes,
                spectator_weekend_passes=spec_payload.spectator_weekend_passes,
                event_id=spec_payload.event_id,
                paypal_service=PayPalService(),
            )
            return MobileStartResponse.model_validate(result)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc

    raise HTTPException(400, "payment_type must be registration or spectator")


@router.post("/{payment_id}/checkout-opened")
async def checkout_opened(payment_id: str):
    try:
        return await MobilePaymentOrchestrator.mark_approval_pending(payment_id)
    except ValueError as exc:
        msg = str(exc)
        if msg == "Payment not found":
            raise HTTPException(404, msg) from exc
        raise HTTPException(400, msg) from exc


@router.post("/{payment_id}/approve", response_model=MobileApproveResponse)
async def approve_payment(payment_id: str):
    try:
        return await MobilePaymentOrchestrator.approve(
            payment_id,
            paypal_service=PayPalService(),
        )
    except ValueError as exc:
        msg = str(exc)
        if msg == "Payment not found":
            raise HTTPException(404, msg) from exc
        raise HTTPException(400, msg) from exc


@router.get("/{payment_id}/status", response_model=MobileStatusResponse)
async def payment_status(payment_id: str):
    try:
        return MobilePaymentOrchestrator.get_status(payment_id)
    except ValueError as exc:
        raise HTTPException(404, str(exc)) from exc


@router.post("/{payment_id}/cancel")
async def cancel_payment(payment_id: str):
    try:
        return MobilePaymentOrchestrator.cancel(payment_id)
    except ValueError as exc:
        msg = str(exc)
        if msg == "Payment not found":
            raise HTTPException(404, msg) from exc
        raise HTTPException(400, msg) from exc
