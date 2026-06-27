"""PayPal checkout flow for spectator ticket sales (mobile + admin portal)."""

from __future__ import annotations

import logging

from core.models.event import Event
from core.models.hydrodrags import HydroDragsConfig
from core.models.paypal import PayPalCheckout
from core.models.spectator_ticket import SpectatorTicket
from core.services.ticket_attendee import (
    category_for_mobile_ticket,
    normalize_admin_attendee_category,
    read_attendee_category,
)
from utils import utcnow
from utils.paypal_service import PayPalService

logger = logging.getLogger(__name__)


def compute_spectator_total(
    *,
    single_day_passes: int,
    weekend_passes: int,
) -> float:
    config = HydroDragsConfig.get()
    total = 0.0
    if single_day_passes:
        total += single_day_passes * float(config.spectator_single_day_price)
    if weekend_passes:
        total += weekend_passes * float(config.spectator_weekend_price)
    return round(total, 2)


def compute_spectator_pricing(
    *,
    single_day_passes: int,
    weekend_passes: int,
) -> dict:
    """Server-authoritative spectator ticket pricing breakdown."""
    config = HydroDragsConfig.get()
    line_items: list[dict] = []
    total = 0.0

    if single_day_passes:
        unit = float(config.spectator_single_day_price)
        amount = single_day_passes * unit
        line_items.append(
            {
                "type": "spectator_single_day",
                "label": "Spectator single day pass",
                "quantity": single_day_passes,
                "unit_price": unit,
                "amount": amount,
            }
        )
        total += amount

    if weekend_passes:
        unit = float(config.spectator_weekend_price)
        amount = weekend_passes * unit
        line_items.append(
            {
                "type": "spectator_weekend",
                "label": "Spectator weekend pass",
                "quantity": weekend_passes,
                "unit_price": unit,
                "amount": amount,
            }
        )
        total += amount

    total = round(total, 2)
    return {
        "line_items": line_items,
        "subtotal": total,
        "discount_amount": 0.0,
        "total_amount": total,
        "promo_code": None,
        "spectator_single_day_price": float(config.spectator_single_day_price),
        "spectator_weekend_price": float(config.spectator_weekend_price),
        "currency": "USD",
    }


class SpectatorCheckoutService:
    @staticmethod
    async def create_checkout(
        *,
        checkout_type: str,
        purchaser_name: str,
        purchaser_phone: str | None,
        purchaser_email: str | None,
        spectator_single_day_passes: int,
        spectator_weekend_passes: int,
        return_url: str,
        cancel_url: str,
        event_id: str | None = None,
        purchaser_zip: str | None = None,
        attendee_category: str | None = None,
        paypal_service: PayPalService | None = None,
    ) -> dict:
        total = compute_spectator_total(
            single_day_passes=spectator_single_day_passes,
            weekend_passes=spectator_weekend_passes,
        )
        if total <= 0:
            raise ValueError("No spectator tickets selected")

        event = None
        if event_id:
            event = Event.objects(id=event_id).first()
            if not event:
                raise ValueError("Event not found")

        paypal = paypal_service or PayPalService()
        order = await paypal.create_order(
            amount=total,
            return_url=return_url,
            cancel_url=cancel_url,
            metadata={"type": "spectator", "reference_id": str(event.id) if event else "spectator"},
        )

        approval_url = next(
            link["href"] for link in order["links"] if link["rel"] == "approve"
        )

        category = None
        if attendee_category is not None:
            category = normalize_admin_attendee_category(attendee_category)

        checkout = PayPalCheckout(
            paypal_order_id=order["id"],
            checkout_type=checkout_type,
            event=event,
            purchaser_name=purchaser_name.strip(),
            purchaser_phone=(purchaser_phone or "").strip() or None,
            purchaser_email=(purchaser_email or "").strip() or None,
            billing_zip=purchaser_zip,
            spectator_single_day_passes=spectator_single_day_passes,
            spectator_weekend_passes=spectator_weekend_passes,
            spectator_attendee_category=category,
            total_amount=total,
            is_captured=False,
        )
        checkout.save()

        return {
            "paypal_order_id": order["id"],
            "approval_url": approval_url,
            "amount": total,
        }

    @staticmethod
    def _ticket_category(checkout: PayPalCheckout, *, mobile: bool) -> str:
        if mobile:
            return category_for_mobile_ticket()
        raw = getattr(checkout, "spectator_attendee_category", None)
        return normalize_admin_attendee_category(raw or "spectator")

    @staticmethod
    def _create_missing_tickets(checkout: PayPalCheckout, *, mobile: bool) -> list[SpectatorTicket]:
        category = SpectatorCheckoutService._ticket_category(checkout, mobile=mobile)
        email = (checkout.purchaser_email or "").strip() or None
        phone = (checkout.purchaser_phone or "").strip() or ""
        name = checkout.purchaser_name or "Unknown"

        single_day_existing = SpectatorTicket.objects(
            payment=checkout,
            ticket_type="single_day",
        ).count()
        weekend_existing = SpectatorTicket.objects(
            payment=checkout,
            ticket_type="weekend",
        ).count()

        created: list[SpectatorTicket] = []
        single_day_to_create = max(
            0, int(checkout.spectator_single_day_passes or 0) - int(single_day_existing)
        )
        weekend_to_create = max(
            0, int(checkout.spectator_weekend_passes or 0) - int(weekend_existing)
        )

        for _ in range(single_day_to_create):
            created.append(
                SpectatorTicket(
                    event=checkout.event,
                    purchaser_name=name,
                    purchaser_phone=phone,
                    purchaser_email=email,
                    ticket_type="single_day",
                    payment=checkout,
                    attendee_category=category,
                ).save()
            )
        for _ in range(weekend_to_create):
            created.append(
                SpectatorTicket(
                    event=checkout.event,
                    purchaser_name=name,
                    purchaser_phone=phone,
                    purchaser_email=email,
                    ticket_type="weekend",
                    payment=checkout,
                    attendee_category=category,
                ).save()
            )
        return created

    @staticmethod
    def _tickets_payload(tickets: list[SpectatorTicket]) -> list[dict]:
        return [
            {"ticket_code": t.ticket_code, "ticket_type": t.ticket_type}
            for t in tickets
        ]

    @staticmethod
    async def capture_checkout(
        *,
        paypal_order_id: str,
        checkout_type: str | None = None,
        mobile: bool = False,
        send_admin_ticket_email: bool = False,
        skip_paypal_capture: bool = False,
        paypal_service: PayPalService | None = None,
        email_service=None,
        settings=None,
    ) -> dict:
        qs = {"paypal_order_id": paypal_order_id}
        if checkout_type:
            qs["checkout_type"] = checkout_type
        checkout = PayPalCheckout.objects(**qs).first()
        if not checkout:
            raise ValueError("Checkout not found")

        if checkout.is_captured:
            existing = list(SpectatorTicket.objects(payment=checkout))
            return {
                "status": "already_captured",
                "tickets": SpectatorCheckoutService._tickets_payload(existing),
            }

        locked = PayPalCheckout.objects(
            id=checkout.id,
            is_captured=False,
            capture_processing__ne=True,
        ).modify(new=True, set__capture_processing=True)
        if not locked:
            refreshed = PayPalCheckout.objects(id=checkout.id).first()
            if refreshed and refreshed.is_captured:
                existing = list(SpectatorTicket.objects(payment=refreshed))
                return {
                    "status": "already_captured",
                    "tickets": SpectatorCheckoutService._tickets_payload(existing),
                }
            raise ValueError("Checkout is currently being processed")

        checkout = locked
        try:
            if not skip_paypal_capture:
                paypal = paypal_service or PayPalService()
                await paypal.capture_order(order_id=paypal_order_id)
            else:
                logger.info(
                    "Staff-verified finalize for spectator checkout order=%s (PayPal capture skipped)",
                    paypal_order_id,
                )

            SpectatorCheckoutService._create_missing_tickets(checkout, mobile=mobile)

            checkout.is_captured = True
            checkout.captured_at = utcnow()
            checkout.save()

            all_tickets = list(SpectatorTicket.objects(payment=checkout))
            email_sent = False
            email_error: str | None = None

            if checkout.purchaser_email:
                if send_admin_ticket_email and email_service and settings:
                    try:
                        await email_service.send_admin_issued_spectator_tickets(
                            to_email=checkout.purchaser_email,
                            purchaser_name=checkout.purchaser_name or "Guest",
                            tickets=[
                                {
                                    "ticket_code": t.ticket_code,
                                    "ticket_type": t.ticket_type,
                                    "attendee_category": read_attendee_category(t),
                                }
                                for t in all_tickets
                            ],
                        )
                        email_sent = True
                    except Exception as exc:
                        email_error = str(exc)
                        logger.warning(
                            "Admin spectator ticket email failed order=%s error=%s",
                            checkout.paypal_order_id,
                            exc,
                        )
                elif mobile and email_service and settings:
                    try:
                        await email_service.send_purchase_receipt(
                            to_email=checkout.purchaser_email,
                            purchaser_name=checkout.purchaser_name,
                            paypal_order_id=checkout.paypal_order_id,
                            amount=float(checkout.total_amount or 0),
                            tickets=SpectatorCheckoutService._tickets_payload(all_tickets),
                        )
                    except Exception as exc:
                        logger.warning(
                            "Spectator receipt email failed order=%s error=%s",
                            checkout.paypal_order_id,
                            exc,
                        )

            out = {
                "status": "staff_verified" if skip_paypal_capture else "captured",
                "tickets": SpectatorCheckoutService._tickets_payload(all_tickets),
            }
            if send_admin_ticket_email:
                out["email_sent"] = email_sent
                out["email_error"] = email_error
            return out
        finally:
            PayPalCheckout.objects(id=checkout.id).update(
                set__capture_processing=False,
            )
