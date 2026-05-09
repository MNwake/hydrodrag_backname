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
from utils.email_service import EmailService
from utils import utcnow

logger = logging.getLogger(__name__)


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
        pwc: PWC,
        class_keys: list[str],
    ) -> list[EventRegistration]:
        if not self.event:
            raise ValueError("Event is required")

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
                pwc=pwc,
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

    async def create_paypal_checkout(
            self,
            *,
            racer: Racer,
            class_entries_map: dict[str, str],  # 🔥 FIX
            spectator_single_day_passes: int = 0,
            spectator_weekend_passes: int = 0,
            purchase_ihra_membership: bool = False,
            promo_code: Optional[str] = None,
            paypal_service,
            return_url: str,
            cancel_url: str,
    ) -> dict:

        if not self.event:
            raise ValueError("Event is required")

        config = HydroDragsConfig.get()
        class_map = {c.key: c for c in self.event.classes if c.is_active}

        total = 0.0
        discount = 0.0

        class_prices = []
        valid_entries = {}

        for class_key, pwc_id in class_entries_map.items():
            event_class = class_map.get(class_key)
            if not event_class:
                continue

            class_prices.append(float(event_class.price))
            valid_entries[class_key] = pwc_id  # 🔥 store real pwc_id

        class_total = sum(class_prices)
        applied_promo = None

        if promo_code:
            normalized = promo_code.strip().upper()

            promo = next(
                (
                    p for p in (config.promo_codes or [])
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

        total += (class_total - discount)

        if purchase_ihra_membership:
            total += float(config.ihra_membership_price)

        if spectator_single_day_passes:
            total += spectator_single_day_passes * float(config.spectator_single_day_price)

        if spectator_weekend_passes:
            total += spectator_weekend_passes * float(config.spectator_weekend_price)

        total = max(0.0, round(total, 2))
        discount = round(discount, 2)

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
                reg.save()
                registrations_written += 1

            if free_checkout.purchase_ihra_membership:
                racer.membership_purchased_at = free_checkout.created_at
                racer.membership_number = racer.membership_number or f"IHRA-{racer.id}"
                racer.save()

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
            # 1️⃣ Capture with PayPal
            capture = await paypal_service.capture_order(order_id=paypal_order_id)
            status_ = capture.get("status")

            if status_ != "COMPLETED":
                return {
                    "success": False,
                    "paypal_order_id": paypal_order_id,
                    "paypal_status": status_,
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
                reg.save()
                registrations_written += 1

            # 3️⃣ IHRA Membership (FIXED)
            if checkout.purchase_ihra_membership:
                racer.membership_purchased_at = checkout.created_at
                racer.membership_number = racer.membership_number or f"IHRA-{racer.id}"
                racer.save()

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
                    amount=float(capture["purchase_units"][0]["payments"]["captures"][0]["amount"]["value"]),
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