"""Thin orchestration layer for mobile PayPal checkout — wraps existing finalization logic."""

from __future__ import annotations

import logging
from datetime import timedelta
from typing import Any
from uuid import uuid4

from core.constants.payment_status import ACTIVE_MOBILE_STATUSES, TERMINAL_STATUSES, PaymentStatus
from core.controllers.registration_controller import EventRegistrationController
from core.models.event import Event
from core.models.paypal import PayPalCheckout
from core.models.racer import Racer
from core.models.spectator_ticket import SpectatorTicket
from core.services.payment_transition_log import log_payment_transition
from core.services.spectator_checkout_service import (
    SpectatorCheckoutService,
    compute_spectator_pricing,
)
from utils import coerce_utc_aware, utcnow
from utils.dependencies import settings
from utils.email_service import EmailService
from utils.paypal_service import PayPalService
from core.services.waiver_service import require_signed_waiver_for_payment

logger = logging.getLogger(__name__)

MOBILE_RETURN_URL = lambda: settings.mobile_paypal_return_url
MOBILE_CANCEL_URL = lambda: settings.mobile_paypal_return_url


def _expiry_minutes() -> int:
    return max(1, int(settings.payment_checkout_expiry_minutes))


def _expires_at_from_now():
    return utcnow() + timedelta(minutes=_expiry_minutes())


def _iso(dt) -> str | None:
    if not dt:
        return None
    if dt.tzinfo is None:
        return dt.isoformat() + "Z"
    return dt.isoformat()


def _checkout_matches_pricing(checkout: PayPalCheckout, pricing: dict) -> bool:
    """Reuse an open checkout only when the promo set and amount are unchanged."""
    stored_promo = (getattr(checkout, "promo_code", None) or "").strip()
    quoted_promo = (pricing.get("promo_code") or "").strip()
    stored_total = round(float(getattr(checkout, "total_amount", 0) or 0), 2)
    quoted_total = round(float(pricing.get("total_amount") or 0), 2)
    return stored_promo == quoted_promo and stored_total == quoted_total


def _pricing_payload(pricing: dict) -> dict:
    return {
        "line_items": pricing.get("line_items") or [],
        "subtotal": pricing.get("subtotal", 0.0),
        "discount_amount": pricing.get("discount_amount", 0.0),
        "total_amount": pricing.get("total_amount", 0.0),
        "promo_code": pricing.get("promo_code"),
        "promo_codes": pricing.get("promo_codes") or [],
        "promo_error": pricing.get("promo_error"),
        "promo_valid": pricing.get("promo_valid"),
        "spectator_single_day_price": pricing.get("spectator_single_day_price"),
        "spectator_weekend_price": pricing.get("spectator_weekend_price"),
        "currency": pricing.get("currency", "USD"),
    }


def transition_checkout(
    checkout: PayPalCheckout,
    new_status: str,
    *,
    source: str,
    detail: str | None = None,
    extra_fields: dict | None = None,
) -> PayPalCheckout:
    before = checkout.effective_status()
    if before == new_status:
        return checkout

    history = list(checkout.status_history or [])
    history.append(
        {
            "status": new_status,
            "at": _iso(utcnow()),
            "source": source,
            "detail": detail,
        }
    )
    checkout.status = new_status
    checkout.status_history = history
    if extra_fields:
        for key, val in extra_fields.items():
            setattr(checkout, key, val)
    checkout.save()
    log_payment_transition(
        checkout,
        status_before=before,
        status_after=new_status,
        source=source,
        detail=detail,
    )
    return checkout


def expire_checkout_if_needed(checkout: PayPalCheckout, *, source: str = "expiration") -> PayPalCheckout:
    if checkout.effective_status() in TERMINAL_STATUSES:
        return checkout
    expires_at = coerce_utc_aware(checkout.expires_at)
    if not expires_at:
        return checkout
    if utcnow() <= expires_at:
        return checkout
    if checkout.is_captured:
        return checkout
    return transition_checkout(
        checkout,
        PaymentStatus.EXPIRED,
        source=source,
        detail="Checkout expired",
    )


def get_checkout_by_payment_id(payment_id: str) -> PayPalCheckout | None:
    checkout = PayPalCheckout.objects(payment_id=payment_id).first()
    if not checkout:
        return None
    return expire_checkout_if_needed(checkout, source="recovery")


def _find_active_registration_checkout(event: Event, racer: Racer) -> PayPalCheckout | None:
    candidates = PayPalCheckout.objects(
        event=event,
        racer=racer,
        is_captured=False,
    ).order_by("-created_at")
    for checkout in candidates:
        if checkout.checkout_type in ("spectator", "spectator_admin", "shirt", "admin_registration"):
            continue
        if checkout.payment_type == "spectator":
            continue
        checkout = expire_checkout_if_needed(checkout, source="mobile")
        status = checkout.effective_status()
        if status in TERMINAL_STATUSES:
            continue
        if status in ACTIVE_MOBILE_STATUSES or checkout.status is None:
            return checkout
    return None


def _init_mobile_fields(
    checkout: PayPalCheckout,
    *,
    payment_type: str,
    source: str = "mobile",
) -> PayPalCheckout:
    if not checkout.payment_id:
        checkout.payment_id = str(uuid4())
    checkout.payment_type = payment_type
    if not checkout.expires_at:
        checkout.expires_at = _expires_at_from_now()
    if not checkout.status:
        checkout.status = PaymentStatus.PENDING
        checkout.status_history = [
            {
                "status": PaymentStatus.PENDING,
                "at": _iso(utcnow()),
                "source": source,
                "detail": "Mobile checkout initialized",
            }
        ]
    checkout.save()
    log_payment_transition(
        checkout,
        status_before=None,
        status_after=checkout.status,
        source=source,
        detail="Mobile checkout fields initialized",
    )
    return checkout


def _start_response(checkout: PayPalCheckout, pricing: dict, *, extra: dict | None = None) -> dict:
    payload = {
        "payment_id": checkout.payment_id,
        "paypal_order_id": checkout.paypal_order_id,
        "approval_url": (extra or {}).get("approval_url", ""),
        "client_id": settings.paypal_client_id,
        "environment": "sandbox" if "sandbox" in settings.paypal_base_url.lower() else "live",
        "status": checkout.effective_status(),
        "expires_at": _iso(checkout.expires_at),
        "pricing": _pricing_payload(pricing),
        "free_checkout": bool(extra and extra.get("free_checkout")),
    }
    if extra:
        payload.update(extra)
    return payload


def _completion_payload(checkout: PayPalCheckout) -> dict:
    payload: dict[str, Any] = {
        "payment_id": checkout.payment_id,
        "paypal_order_id": checkout.paypal_order_id,
        "status": checkout.effective_status(),
        "total_amount": float(checkout.total_amount or 0),
    }
    if checkout.payment_type in ("registration", "free_registration"):
        payload["payment_type"] = "registration"
        payload["success"] = True
        payload["free_checkout"] = checkout.payment_type == "free_registration"
    elif checkout.payment_type == "spectator":
        tickets = list(SpectatorTicket.objects(payment=checkout))
        payload["payment_type"] = "spectator"
        payload["success"] = True
        payload["tickets"] = [
            {"ticket_code": t.ticket_code, "ticket_type": t.ticket_type} for t in tickets
        ]
    return payload


class MobilePaymentOrchestrator:
    @staticmethod
    def quote_registration(
        *,
        event: Event,
        class_entries_map: dict[str, str],
        spectator_single_day_passes: int = 0,
        spectator_weekend_passes: int = 0,
        purchase_ihra_membership: bool = False,
        promo_code: str | None = None,
        promo_codes: list[str] | None = None,
    ) -> dict:
        controller = EventRegistrationController(event=event)
        pricing = controller.compute_registration_pricing(
            class_entries_map=class_entries_map,
            spectator_single_day_passes=spectator_single_day_passes,
            spectator_weekend_passes=spectator_weekend_passes,
            purchase_ihra_membership=purchase_ihra_membership,
            promo_code=promo_code,
            promo_codes=promo_codes,
        )
        return {"payment_type": "registration", "pricing": _pricing_payload(pricing)}

    @staticmethod
    def quote_spectator(
        *,
        spectator_single_day_passes: int,
        spectator_weekend_passes: int,
    ) -> dict:
        pricing = compute_spectator_pricing(
            single_day_passes=spectator_single_day_passes,
            weekend_passes=spectator_weekend_passes,
        )
        return {"payment_type": "spectator", "pricing": _pricing_payload(pricing)}

    @staticmethod
    async def start_registration(
        *,
        event: Event,
        racer: Racer,
        class_entries_map: dict[str, str],
        spectator_single_day_passes: int = 0,
        spectator_weekend_passes: int = 0,
        purchase_ihra_membership: bool = False,
        promo_code: str | None = None,
        promo_codes: list[str] | None = None,
        paypal_service: PayPalService | None = None,
    ) -> dict:
        require_signed_waiver_for_payment(event, racer)
        controller = EventRegistrationController(event=event)
        pricing = controller.compute_registration_pricing(
            class_entries_map=class_entries_map,
            spectator_single_day_passes=spectator_single_day_passes,
            spectator_weekend_passes=spectator_weekend_passes,
            purchase_ihra_membership=purchase_ihra_membership,
            promo_code=promo_code,
            promo_codes=promo_codes,
        )
        existing = _find_active_registration_checkout(event, racer)
        if (
            existing
            and existing.payment_id
            and _checkout_matches_pricing(existing, pricing)
        ):
            return _start_response(existing, pricing, extra={"existing_checkout": True})

        paypal = paypal_service or PayPalService()

        result = await controller.create_paypal_checkout(
            racer=racer,
            class_entries_map=class_entries_map,
            spectator_single_day_passes=spectator_single_day_passes,
            spectator_weekend_passes=spectator_weekend_passes,
            purchase_ihra_membership=purchase_ihra_membership,
            promo_code=promo_code,
            promo_codes=promo_codes,
            paypal_service=paypal,
            return_url=MOBILE_RETURN_URL(),
            cancel_url=MOBILE_CANCEL_URL(),
        )

        order_id = result.get("paypal_order_id")
        checkout = PayPalCheckout.objects(paypal_order_id=order_id).first()
        if not checkout:
            raise ValueError("Checkout record not found after creation")

        if result.get("free_checkout"):
            _init_mobile_fields(checkout, payment_type="free_registration")
            transition_checkout(
                checkout,
                PaymentStatus.COMPLETED,
                source="mobile",
                extra_fields={
                    "is_captured": True,
                    "completed_at": utcnow(),
                    "capture_at": utcnow(),
                },
            )
            return _start_response(
                checkout,
                pricing,
                extra={
                    "free_checkout": True,
                    "success": True,
                    "completed": True,
                    "result": _completion_payload(checkout),
                },
            )

        _init_mobile_fields(checkout, payment_type="registration")
        return _start_response(
            checkout,
            pricing,
            extra={"approval_url": result.get("approval_url", "")},
        )

    @staticmethod
    async def start_spectator(
        *,
        purchaser_name: str,
        purchaser_phone: str | None,
        purchaser_email: str | None,
        spectator_single_day_passes: int,
        spectator_weekend_passes: int,
        event_id: str | None = None,
        purchaser_zip: str | None = None,
        paypal_service: PayPalService | None = None,
    ) -> dict:
        pricing = compute_spectator_pricing(
            single_day_passes=spectator_single_day_passes,
            weekend_passes=spectator_weekend_passes,
        )
        if pricing["total_amount"] <= 0:
            raise ValueError("No spectator tickets selected")

        result = await SpectatorCheckoutService.create_checkout(
            checkout_type="spectator",
            purchaser_name=purchaser_name,
            purchaser_phone=purchaser_phone,
            purchaser_email=purchaser_email,
            purchaser_zip=purchaser_zip,
            spectator_single_day_passes=spectator_single_day_passes,
            spectator_weekend_passes=spectator_weekend_passes,
            event_id=event_id,
            return_url=MOBILE_RETURN_URL(),
            cancel_url=MOBILE_CANCEL_URL(),
            paypal_service=paypal_service or PayPalService(),
        )

        checkout = PayPalCheckout.objects(paypal_order_id=result["paypal_order_id"]).first()
        if not checkout:
            raise ValueError("Checkout record not found after creation")
        _init_mobile_fields(checkout, payment_type="spectator")
        return _start_response(
            checkout,
            pricing,
            extra={"approval_url": result.get("approval_url", "")},
        )

    @staticmethod
    async def mark_approval_pending(payment_id: str) -> dict:
        checkout = get_checkout_by_payment_id(payment_id)
        if not checkout:
            raise ValueError("Payment not found")
        if checkout.effective_status() == PaymentStatus.EXPIRED:
            raise ValueError("Payment expired — start a new checkout")
        if checkout.effective_status() in (PaymentStatus.COMPLETED, PaymentStatus.CAPTURED):
            return {"status": checkout.effective_status()}
        transition_checkout(
            checkout,
            PaymentStatus.APPROVAL_PENDING,
            source="mobile",
            detail="PayPal SDK checkout opened",
        )
        return {"status": checkout.effective_status()}

    @staticmethod
    async def approve(payment_id: str, *, paypal_service: PayPalService | None = None) -> dict:
        checkout = get_checkout_by_payment_id(payment_id)
        if not checkout:
            raise ValueError("Payment not found")
        if checkout.effective_status() == PaymentStatus.EXPIRED:
            raise ValueError("Payment expired — start a new checkout")
        if checkout.is_captured or checkout.effective_status() == PaymentStatus.COMPLETED:
            return {"status": "completed", "result": _completion_payload(checkout)}

        transition_checkout(
            checkout,
            PaymentStatus.CAPTURE_PENDING,
            source="mobile",
            detail="Approve requested",
        )
        checkout.reload()

        paypal = paypal_service or PayPalService()
        try:
            if checkout.payment_type in ("registration", "free_registration"):
                if not checkout.event or not checkout.racer:
                    raise ValueError("Registration checkout missing event or racer")
                controller = EventRegistrationController(event=checkout.event)
                result = await controller.capture_paypal_checkout(
                    racer=checkout.racer,
                    paypal_order_id=checkout.paypal_order_id,
                    paypal_service=paypal,
                )
                checkout.reload()
                if not result.get("success"):
                    transition_checkout(
                        checkout,
                        PaymentStatus.FAILED,
                        source="mobile",
                        detail=result.get("error"),
                    )
                    return {
                        "status": PaymentStatus.FAILED,
                        "error": result.get("error"),
                        "paypal_order_id": checkout.paypal_order_id,
                    }
                transition_checkout(
                    checkout,
                    PaymentStatus.COMPLETED,
                    source="mobile",
                    extra_fields={
                        "completed_at": utcnow(),
                        "capture_at": checkout.captured_at or utcnow(),
                    },
                )
                checkout.reload()
                return {"status": "completed", "result": _completion_payload(checkout)}

            if checkout.payment_type == "spectator":
                email = EmailService(settings)
                result = await SpectatorCheckoutService.capture_checkout(
                    paypal_order_id=checkout.paypal_order_id,
                    mobile=True,
                    paypal_service=paypal,
                    email_service=email,
                    settings=settings,
                )
                checkout.reload()
                transition_checkout(
                    checkout,
                    PaymentStatus.COMPLETED,
                    source="mobile",
                    extra_fields={
                        "completed_at": utcnow(),
                        "capture_at": checkout.captured_at or utcnow(),
                    },
                )
                checkout.reload()
                return {
                    "status": "completed",
                    "result": {
                        **_completion_payload(checkout),
                        "capture_status": result.get("status"),
                    },
                }

            raise ValueError("Unsupported payment type")
        except ValueError:
            checkout.reload()
            if checkout.effective_status() not in TERMINAL_STATUSES:
                transition_checkout(checkout, PaymentStatus.FAILED, source="mobile")
            raise

    @staticmethod
    def get_status(payment_id: str) -> dict:
        checkout = get_checkout_by_payment_id(payment_id)
        if not checkout:
            raise ValueError("Payment not found")

        status = checkout.effective_status()
        payload = {
            "payment_id": checkout.payment_id,
            "paypal_order_id": checkout.paypal_order_id,
            "payment_type": checkout.payment_type,
            "status": status,
            "expires_at": _iso(checkout.expires_at),
            "is_expired": status == PaymentStatus.EXPIRED,
        }
        if status == PaymentStatus.COMPLETED or checkout.is_captured:
            payload["result"] = _completion_payload(checkout)
        return payload

    @staticmethod
    def cancel(payment_id: str) -> dict:
        checkout = get_checkout_by_payment_id(payment_id)
        if not checkout:
            raise ValueError("Payment not found")
        if checkout.is_captured:
            raise ValueError("Cannot cancel a completed payment")
        transition_checkout(checkout, PaymentStatus.CANCELED, source="mobile")
        return {"status": PaymentStatus.CANCELED, "payment_id": payment_id}
