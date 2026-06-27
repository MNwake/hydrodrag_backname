"""Admin-created racer registrations with manual/comp payment."""

from __future__ import annotations

from uuid import uuid4

from core.controllers.registration_controller import EventRegistrationController
from core.models.event import Event
from core.models.hydrodrags import HydroDragsConfig
from core.models.paypal import PayPalCheckout
from core.models.racer import Racer
from core.models.registration import EventRegistration
from core.services.racer_qr_service import ensure_qr_code
from utils import utcnow


async def create_admin_registrations(
    *,
    event: Event,
    racer: Racer,
    pwc_identifier: str,
    class_keys: list[str],
    payment_method: str,
    mark_paid: bool = True,
    promo_code: str | None = None,
    notes: str | None = None,
) -> tuple[list[EventRegistration], PayPalCheckout | None]:
    """
    Create registrations + optional synthetic checkout for reporting/QR.
    payment_method: paypal | cash | check | complimentary
    """
    method = (payment_method or "complimentary").lower()
    controller = EventRegistrationController(event=event)
    regs = await controller.register_for_classes(
        racer=racer,
        pwc_identifier=pwc_identifier,
        class_keys=class_keys,
    )
    if not regs:
        existing = list(
            EventRegistration.objects(
                event=event, racer=racer, class_key__in=class_keys
            )
        )
        regs = existing

    class_map = {c.key: c for c in event.classes if c.is_active}
    class_entries = {k: pwc_identifier for k in class_keys if k in class_map}
    class_prices = [float(class_map[k].price) for k in class_entries]
    class_total = sum(class_prices)
    discount = 0.0
    applied_promo = None

    if promo_code:
        config = HydroDragsConfig.get()
        normalized = promo_code.strip().upper()
        promo = next(
            (
                p
                for p in (config.promo_codes or [])
                if p.code.upper() == normalized and p.is_active
            ),
            None,
        )
        if promo and class_prices:
            applied_promo = promo.code
            if promo.type == "single_class":
                discount = min(class_prices)
            elif promo.type == "all_classes":
                discount = class_total

    if method == "complimentary":
        total_amount = 0.0
        discount = class_total
    else:
        total_amount = max(0.0, round(class_total - discount, 2))

    prefix = "COMP-" if method == "complimentary" else f"MANUAL-{method.upper()}-"
    checkout = PayPalCheckout(
        paypal_order_id=f"{prefix}{uuid4().hex}",
        event=event,
        racer=racer,
        class_entries=class_entries,
        promo_code=applied_promo,
        discount_applied=round(discount, 2),
        total_amount=total_amount,
        is_captured=bool(mark_paid),
        captured_at=utcnow() if mark_paid else None,
    )
    checkout.save()

    updated: list[EventRegistration] = []
    for reg in regs:
        reg.registration_source = "admin"
        reg.admin_payment_method = method
        reg.is_paid = bool(mark_paid)
        reg.payment = checkout
        ensure_qr_code(reg)
        reg.save()
        updated.append(reg)

    return updated, checkout
