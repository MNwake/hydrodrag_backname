import logging
from typing import Optional
from uuid import uuid4

from core.controllers.ticket_controller import TicketController
from core.models.hydrodrags import HydroDragsConfig
from core.models.paypal import PayPalCheckout
from core.models.registration import EventRegistration
from core.models.event import Event
from core.models.pwc import PWC
from core.models.racer import Racer
from core.models.spectator_ticket import SpectatorTicket
from utils.dependencies import settings
from core.services.membership_number_service import ensure_membership_number
from core.services.racer_qr_service import ensure_qr_code, send_racer_qr_email
from core.services.waiver_service import require_signed_waiver_for_payment
from utils.email_service import EmailService
from utils import utcnow

logger = logging.getLogger(__name__)


_CLASS_PROMO_TYPES = {"single_class", "all_classes"}


def _match_active_promo(config, promo_code: str | None):
    if not promo_code:
        return None
    normalized = promo_code.strip().upper()
    return next(
        (
            p
            for p in (config.promo_codes or [])
            if (p.code or "").upper() == normalized and p.is_active
        ),
        None,
    )


def _requested_promo_codes(
    promo_code: str | None = None,
    promo_codes: list[str] | None = None,
) -> list[str]:
    """A provided list wins over the legacy single-code field."""
    raw = promo_codes if promo_codes is not None else ([promo_code] if promo_code else [])
    requested: list[str] = []
    for code in raw:
        normalized = (code or "").strip().upper()
        if normalized:
            requested.append(normalized)
    return requested


def _resolve_promos(config, requested: list[str]) -> tuple[list, str | None]:
    """Keep the first class promo and the first IHRA promo, in request order.

    Returns (accepted promos, first rejection). Rejection is one of
    invalid, duplicate, class_limit, or ihra_limit.
    """
    seen: set[str] = set()
    class_promo = None
    ihra_promo = None
    accepted = []
    promo_error = None

    for code in requested:
        if code in seen:
            if promo_error is None:
                promo_error = "duplicate"
            continue
        seen.add(code)

        promo = _match_active_promo(config, code)
        if promo is None or promo.type not in _CLASS_PROMO_TYPES | {"ihra_membership"}:
            if promo_error is None:
                promo_error = "invalid"
            continue

        if promo.type in _CLASS_PROMO_TYPES:
            if class_promo is not None:
                if promo_error is None:
                    promo_error = "class_limit"
                continue
            class_promo = promo
        elif ihra_promo is not None:
            if promo_error is None:
                promo_error = "ihra_limit"
            continue
        else:
            ihra_promo = promo

        accepted.append(promo)

    return accepted, promo_error


def _promo_application(
    config,
    class_prices: list[float],
    *,
    purchase_ihra_membership: bool,
    ihra_price: float,
    promo_code: str | None = None,
    promo_codes: list[str] | None = None,
) -> dict:
    """Apply at most one class promo and one IHRA promo."""
    requested = _requested_promo_codes(promo_code, promo_codes)
    accepted, promo_error = _resolve_promos(config, requested)

    class_total = sum(class_prices)
    class_discount = 0.0
    membership_discount = 0.0
    class_lines: list[dict] = []
    membership_lines: list[dict] = []
    applied_codes: list[str] = []

    for promo in accepted:
        if promo.type == "single_class" and class_prices:
            amount = min(class_prices)
            class_discount += amount
            applied_codes.append(promo.code)
            if amount:
                class_lines.append(
                    {
                        "type": "discount",
                        "label": f"Promo {promo.code} (single class)",
                        "amount": -amount,
                    }
                )
        elif promo.type == "all_classes" and class_prices:
            class_discount += class_total
            applied_codes.append(promo.code)
            if class_total:
                class_lines.append(
                    {
                        "type": "discount",
                        "label": f"Promo {promo.code} (all classes)",
                        "amount": -class_total,
                    }
                )
        elif promo.type == "ihra_membership":
            amount = float(ihra_price) if purchase_ihra_membership else 0.0
            membership_discount += amount
            applied_codes.append(promo.code)
            if amount:
                membership_lines.append(
                    {
                        "type": "discount",
                        "label": f"Promo {promo.code} (IHRA membership)",
                        "amount": -amount,
                    }
                )

    class_discount = round(class_discount, 2)
    membership_discount = round(membership_discount, 2)
    if not requested:
        promo_valid = None
    else:
        promo_valid = promo_error is None and len(applied_codes) == len(requested)

    return {
        "class_discount": class_discount,
        "membership_discount": membership_discount,
        "class_lines": class_lines,
        "membership_lines": membership_lines,
        "promo_code": ",".join(applied_codes) if applied_codes else None,
        "promo_codes": applied_codes,
        "promo_error": promo_error,
        "promo_valid": promo_valid,
    }


def _paypal_capture_amount(capture: dict, *, fallback: float | None = None) -> float:
    try:
        units = capture.get("purchase_units") or []
        payments = (units[0].get("payments") or {}) if units else {}
        captures = payments.get("captures") or []
        if captures:
            return float(captures[0]["amount"]["value"])
    except (KeyError, IndexError, TypeError, ValueError):
        pass
    if fallback is not None:
        return float(fallback)
    return 0.0


class EventRegistrationController:

    def __init__(self, *, event: Event | None = None, racer: Racer | None = None):
        self.event = event
        self.racer = racer

    # --------------------------------------------------
    # Queries
    # --------------------------------------------------

    async def get_registrations_for_event(self) -> list[EventRegistration]:
        if not self.event:
            raise ValueError("Event is required")

        return (
            EventRegistration.objects(event=self.event)
            .select_related()
        )

    async def get_registrations_for_racer(self) -> list[EventRegistration]:
        if not self.racer:
            raise ValueError("Racer is required")

        return (
            EventRegistration.objects(racer=self.racer)
            .order_by("-created_at")
            .select_related()
        )

    # --------------------------------------------------
    # Mutations
    # --------------------------------------------------

    async def register_for_classes(
        self,
        *,
        racer: Racer,
        class_keys: list[str],
        pwc: PWC | None = None,
        pwc_identifier: str | None = None,
    ) -> list[EventRegistration]:
        if not self.event:
            raise ValueError("Event is required")

        if pwc is not None:
            ident = str(pwc.id)
        elif pwc_identifier and str(pwc_identifier).strip():
            ident = str(pwc_identifier).strip()
        else:
            raise ValueError("PWC is required")

        created = []
        class_map = {c.key: c for c in self.event.classes if c.is_active}

        for key in class_keys:
            event_class = class_map.get(key)
            if not event_class:
                continue

            existing = EventRegistration.objects(
                event=self.event,
                racer=racer,
                class_key=key,
            ).first()

            if existing:
                continue

            reg = EventRegistration(
                event=self.event,
                racer=racer,
                pwc_identifier=ident,
                class_key=event_class.key,
                class_name=event_class.name,
                price=event_class.price,
            )
            reg.save()
            created.append(reg)

        return created

    def record_loss(self, registration: EventRegistration) -> EventRegistration:
        if registration.is_eliminated:
            return registration

        registration.losses += 1
        registration.save()
        return registration

    # --------------------------------------------------
    # Resets
    # --------------------------------------------------

    def reset_all_losses(self):
        return EventRegistration.objects(losses__gt=0).update(losses=0)

    def reset_rider_losses(self, racer: Racer):
        return EventRegistration.objects(
            racer=racer,
            losses__gt=0,
        ).update(losses=0)

    def compute_registration_pricing(
        self,
        *,
        class_entries_map: dict[str, str],
        spectator_single_day_passes: int = 0,
        spectator_weekend_passes: int = 0,
        purchase_ihra_membership: bool = False,
        promo_code: Optional[str] = None,
        promo_codes: Optional[list[str]] = None,
    ) -> dict:
        """Return server-authoritative pricing breakdown without creating a checkout."""
        if not self.event:
            raise ValueError("Event is required")

        config = HydroDragsConfig.get()
        class_map = {c.key: c for c in self.event.classes if c.is_active}

        line_items: list[dict] = []
        class_prices: list[float] = []
        valid_entries: dict[str, str] = {}

        for class_key, pwc_id in class_entries_map.items():
            event_class = class_map.get(class_key)
            if not event_class:
                continue
            price = float(event_class.price)
            class_prices.append(price)
            valid_entries[class_key] = pwc_id
            line_items.append(
                {
                    "type": "class",
                    "label": event_class.name,
                    "class_key": class_key,
                    "amount": price,
                }
            )

        class_total = sum(class_prices)
        ihra_list_price = float(config.ihra_membership_price)
        promos = _promo_application(
            config,
            class_prices,
            purchase_ihra_membership=purchase_ihra_membership,
            ihra_price=ihra_list_price,
            promo_code=promo_code,
            promo_codes=promo_codes,
        )
        discount = promos["class_discount"]
        membership_discount = promos["membership_discount"]
        line_items.extend(promos["class_lines"])

        subtotal = class_total
        total = class_total - discount

        if purchase_ihra_membership:
            line_items.append(
                {
                    "type": "ihra_membership",
                    "label": "IHRA Membership",
                    "amount": ihra_list_price,
                }
            )
            line_items.extend(promos["membership_lines"])
            total += ihra_list_price - membership_discount

        if spectator_single_day_passes:
            day_price = float(config.spectator_single_day_price)
            amount = spectator_single_day_passes * day_price
            line_items.append(
                {
                    "type": "spectator_single_day",
                    "label": "Spectator single day pass",
                    "quantity": spectator_single_day_passes,
                    "unit_price": day_price,
                    "amount": amount,
                }
            )
            total += amount

        if spectator_weekend_passes:
            weekend_price = float(config.spectator_weekend_price)
            amount = spectator_weekend_passes * weekend_price
            line_items.append(
                {
                    "type": "spectator_weekend",
                    "label": "Spectator weekend pass",
                    "quantity": spectator_weekend_passes,
                    "unit_price": weekend_price,
                    "amount": amount,
                }
            )
            total += amount

        total = max(0.0, round(total, 2))
        discount = round(discount, 2)
        membership_discount = round(membership_discount, 2)

        return {
            "line_items": line_items,
            "subtotal": round(subtotal, 2),
            "discount_amount": round(discount + membership_discount, 2),
            "membership_discount": membership_discount,
            "total_amount": total,
            "class_discount": discount,
            "promo_code": promos["promo_code"],
            "promo_codes": promos["promo_codes"],
            "promo_error": promos["promo_error"],
            "promo_valid": promos["promo_valid"],
            "spectator_single_day_price": float(config.spectator_single_day_price),
            "spectator_weekend_price": float(config.spectator_weekend_price),
            "currency": "USD",
            "valid_class_entries": valid_entries,
        }

    async def create_paypal_checkout(
            self,
            *,
            racer: Racer,
            class_entries_map: dict[str, str],  # 🔥 FIX
            spectator_single_day_passes: int = 0,
            spectator_weekend_passes: int = 0,
            purchase_ihra_membership: bool = False,
            promo_code: Optional[str] = None,
            promo_codes: Optional[list[str]] = None,
            paypal_service,
            return_url: str,
            cancel_url: str,
    ) -> dict:

        if not self.event:
            raise ValueError("Event is required")

        require_signed_waiver_for_payment(self.event, racer)

        pricing = self.compute_registration_pricing(
            class_entries_map=class_entries_map,
            spectator_single_day_passes=spectator_single_day_passes,
            spectator_weekend_passes=spectator_weekend_passes,
            purchase_ihra_membership=purchase_ihra_membership,
            promo_code=promo_code,
            promo_codes=promo_codes,
        )
        total = pricing["total_amount"]
        discount = pricing["class_discount"]
        membership_discount = pricing["membership_discount"]
        applied_promo = pricing["promo_code"]
        valid_entries = pricing["valid_class_entries"]

        # Free registrations should bypass PayPal and be finalized immediately.
        if total <= 0:
            free_order_id = f"FREE-{uuid4().hex}"
            free_checkout = PayPalCheckout(
                paypal_order_id=free_order_id,
                event=self.event,
                racer=racer,
                class_entries=valid_entries,
                purchase_ihra_membership=purchase_ihra_membership,
                spectator_single_day_passes=spectator_single_day_passes,
                spectator_weekend_passes=spectator_weekend_passes,
                promo_code=applied_promo,
                discount_applied=discount,
                membership_discount=membership_discount,
                total_amount=total,
                is_captured=True,
            )
            free_checkout.save()

            class_map = {c.key: c for c in self.event.classes if c.is_active}
            registrations_written = 0
            for class_key, pwc_identifier in (free_checkout.class_entries or {}).items():
                event_class = class_map.get(class_key)
                if not event_class:
                    continue

                reg = EventRegistration.objects(
                    event=self.event,
                    racer=racer,
                    class_key=class_key,
                ).first()

                if not reg:
                    reg = EventRegistration(
                        event=self.event,
                        racer=racer,
                        pwc_identifier=pwc_identifier,
                        class_key=event_class.key,
                        class_name=event_class.name,
                        price=float(event_class.price),
                    )

                reg.is_paid = True
                reg.payment = free_checkout
                ensure_qr_code(reg)
                reg.save()
                registrations_written += 1

            if free_checkout.purchase_ihra_membership:
                racer.membership_purchased_at = free_checkout.created_at
                ensure_membership_number(racer)

            TicketController.create_spectator_tickets(
                event=self.event,
                quantity=free_checkout.spectator_single_day_passes or 0,
                ticket_type="single_day",
                purchaser_name=racer.full_name,
                purchaser_phone=racer.phone,
                racer=racer,
                payment=free_checkout,
            )

            TicketController.create_spectator_tickets(
                event=self.event,
                quantity=free_checkout.spectator_weekend_passes or 0,
                ticket_type="weekend",
                purchaser_name=racer.full_name,
                purchaser_phone=racer.phone,
                racer=racer,
                payment=free_checkout,
            )

            for reg in EventRegistration.objects(
                event=self.event, racer=racer, payment=free_checkout
            ):
                await send_racer_qr_email(reg, settings=settings)

            return {
                "success": True,
                "free_checkout": True,
                "paypal_order_id": free_order_id,
                "approval_url": "",
                "amount": total,
                "discount_applied": discount,
                "promo_code": applied_promo,
                "registrations_written": registrations_written,
            }

        # 🔥 Create PayPal order with correct discounted amount
        order = await paypal_service.create_order(
            amount=total,
            return_url=return_url,
            cancel_url=cancel_url,
            metadata={
                "reference_id": f"{self.event.id}:{racer.id}",
                "promo_code": applied_promo,
            },
        )

        approval_url = next(
            link["href"]
            for link in order["links"]
            if link["rel"] == "approve"
        )

        # 🔥 Persist checkout with REAL pwc identifiers
        PayPalCheckout(
            paypal_order_id=order["id"],
            event=self.event,
            racer=racer,
            class_entries=valid_entries,
            purchase_ihra_membership=purchase_ihra_membership,
            spectator_single_day_passes=spectator_single_day_passes,
            spectator_weekend_passes=spectator_weekend_passes,
            promo_code=applied_promo,
            discount_applied=discount,
            membership_discount=membership_discount,
            total_amount=total,
            is_captured=False,
        ).save()

        return {
            "paypal_order_id": order["id"],
            "approval_url": approval_url,
            "amount": total,
            "discount_applied": discount,
            "promo_code": applied_promo,
        }

    async def capture_paypal_checkout(
            self,
            *,
            racer: Racer,
            paypal_order_id: str,
            paypal_service,
    ) -> dict:
        if not self.event:
            raise ValueError("Event is required")

        checkout = PayPalCheckout.objects(paypal_order_id=paypal_order_id).first()
        if not checkout:
            return {
                "success": False,
                "paypal_order_id": paypal_order_id,
                "error": "Checkout not found",
            }

        # Safety check
        if checkout.event.id != self.event.id or checkout.racer.id != racer.id:
            return {
                "success": False,
                "paypal_order_id": paypal_order_id,
                "error": "Checkout does not match racer/event",
            }

        # Idempotent exit
        if checkout.is_captured:
            return {
                "success": True,
                "paypal_order_id": paypal_order_id,
                "paypal_status": "COMPLETED",
                "already_captured": True,
            }

        locked_checkout = PayPalCheckout.objects(
            id=checkout.id,
            is_captured=False,
            capture_processing__ne=True,
        ).modify(
            new=True,
            set__capture_processing=True,
        )
        if not locked_checkout:
            refreshed = PayPalCheckout.objects(id=checkout.id).first()
            if refreshed and refreshed.is_captured:
                return {
                    "success": True,
                    "paypal_order_id": paypal_order_id,
                    "paypal_status": "COMPLETED",
                    "already_captured": True,
                }
            return {
                "success": False,
                "paypal_order_id": paypal_order_id,
                "error": "Checkout is currently being processed",
            }
        checkout = locked_checkout

        try:
            # 1️⃣ Capture with PayPal (idempotent if PayPal already completed)
            try:
                capture = await paypal_service.capture_order(order_id=paypal_order_id)
            except Exception as exc:
                logger.warning(
                    "PayPal capture failed order=%s error=%s",
                    paypal_order_id,
                    exc,
                )
                return {
                    "success": False,
                    "paypal_order_id": paypal_order_id,
                    "error": (
                        "Payment could not be captured. "
                        "Finish approval in PayPal, then try again."
                    ),
                }

            status_ = capture.get("status")

            if status_ != "COMPLETED":
                return {
                    "success": False,
                    "paypal_order_id": paypal_order_id,
                    "paypal_status": status_,
                    "error": "PayPal payment is not completed yet",
                    "raw": capture,
                }

            # 2️⃣ Registrations
            class_map = {c.key: c for c in self.event.classes if c.is_active}
            registrations_written = 0

            for class_key, pwc_identifier in (checkout.class_entries or {}).items():
                event_class = class_map.get(class_key)
                if not event_class:
                    continue

                reg = EventRegistration.objects(
                    event=self.event,
                    racer=racer,
                    class_key=class_key,
                ).first()

                if not reg:
                    reg = EventRegistration(
                        event=self.event,
                        racer=racer,
                        pwc_identifier=pwc_identifier,
                        class_key=event_class.key,
                        class_name=event_class.name,
                        price=float(event_class.price),
                    )

                reg.is_paid = True
                reg.payment = checkout  # 🔥 IMPORTANT FIX
                ensure_qr_code(reg)
                reg.save()
                registrations_written += 1

            # 3️⃣ IHRA Membership (FIXED)
            if checkout.purchase_ihra_membership:
                racer.membership_purchased_at = checkout.created_at
                ensure_membership_number(racer)

            # 4️⃣ Spectator Tickets (REFactored)
            TicketController.create_spectator_tickets(
                event=self.event,
                quantity=checkout.spectator_single_day_passes or 0,
                ticket_type="single_day",
                purchaser_name=racer.full_name,
                purchaser_phone=racer.phone,
                racer=racer,
                payment=checkout,
            )

            TicketController.create_spectator_tickets(
                event=self.event,
                quantity=checkout.spectator_weekend_passes or 0,
                ticket_type="weekend",
                purchaser_name=racer.full_name,
                purchaser_phone=racer.phone,
                racer=racer,
                payment=checkout,
            )

            # 5️⃣ Finalize checkout
            checkout.is_captured = True
            checkout.captured_at = utcnow()
            checkout.save()
            # 🔥 EMAIL RECEIPT + TICKETS
            email = EmailService(settings)

            tickets = SpectatorTicket.objects(payment=checkout)
            try:
                await email.send_purchase_receipt(
                    to_email=racer.email,
                    purchaser_name=racer.full_name,
                    paypal_order_id=paypal_order_id,
                    amount=_paypal_capture_amount(
                        capture,
                        fallback=float(checkout.total_amount or 0),
                    ),
                    tickets=[
                        {
                            "ticket_code": t.ticket_code,
                            "ticket_type": t.ticket_type,
                        }
                        for t in tickets
                    ],
                )
            except Exception as exc:
                logger.warning(
                    "Racer receipt email failed order=%s racer=%s error=%s",
                    paypal_order_id,
                    racer.id,
                    exc,
                )

            for reg in EventRegistration.objects(
                event=self.event, racer=racer, payment=checkout
            ):
                await send_racer_qr_email(reg, settings=settings)

            return {
                "success": True,
                "paypal_order_id": paypal_order_id,
                "paypal_status": status_,
                "registrations_written": registrations_written,
            }
        finally:
            PayPalCheckout.objects(id=checkout.id).update(
                set__capture_processing=False,
            )