"""PayPal checkout flow for admin-initiated racer registrations."""

from __future__ import annotations

from core.controllers.registration_controller import EventRegistrationController
from core.models.event import Event
from core.models.paypal import PayPalCheckout
from core.models.racer import Racer
from core.services.racer_pwc_resolver import resolve_racer_pwc_identifier
from core.models.registration import EventRegistration
from utils.paypal_service import PayPalService


class AdminRegistrationCheckoutService:
    @staticmethod
    async def create_checkout(
        *,
        event_id: str,
        racer_id: str,
        pwc_id: str,
        class_keys: list[str],
        promo_code: str | None = None,
        return_url: str,
        cancel_url: str,
        paypal_service: PayPalService | None = None,
    ) -> dict:
        event = Event.objects(id=event_id).first()
        if not event:
            raise ValueError("Event not found")

        racer = Racer.objects(id=racer_id).first()
        if not racer:
            raise ValueError("Racer not found")

        try:
            pwc_identifier = resolve_racer_pwc_identifier(racer, pwc_id)
        except ValueError as exc:
            raise ValueError(str(exc)) from exc

        class_map = {c.key: c for c in event.classes if c.is_active}
        valid_keys = [k for k in class_keys if k in class_map]
        if not valid_keys:
            raise ValueError("No valid classes selected")

        for key in valid_keys:
            dup = EventRegistration.objects(
                event=event, racer=racer, class_key=key
            ).first()
            if dup:
                raise ValueError(
                    f"Racer already registered for class {class_map[key].name}"
                )

        class_entries = {k: pwc_identifier for k in valid_keys}

        controller = EventRegistrationController(event=event)
        result = await controller.create_paypal_checkout(
            racer=racer,
            class_entries_map=class_entries,
            promo_code=promo_code,
            paypal_service=paypal_service or PayPalService(),
            return_url=return_url,
            cancel_url=cancel_url,
        )

        order_id = result.get("paypal_order_id")
        if not order_id:
            raise ValueError("Failed to create PayPal checkout")

        checkout = PayPalCheckout.objects(paypal_order_id=order_id).first()
        if checkout:
            checkout.checkout_type = "admin_registration"
            checkout.save()

        if result.get("free_checkout"):
            AdminRegistrationCheckoutService._finalize_admin_registrations(
                event=event,
                racer=racer,
                checkout=checkout,
                payment_method="complimentary",
            )
            result["registrations"] = [
                str(r.id)
                for r in EventRegistration.objects(
                    event=event, racer=racer, payment=checkout
                )
            ]

        return result

    @staticmethod
    async def capture_checkout(
        *,
        paypal_order_id: str,
        paypal_service: PayPalService | None = None,
    ) -> dict:
        checkout = PayPalCheckout.objects(
            paypal_order_id=paypal_order_id,
            checkout_type="admin_registration",
        ).first()
        if not checkout:
            raise ValueError("Admin registration checkout not found")

        if not checkout.event or not checkout.racer:
            raise ValueError("Checkout missing event or racer")

        event = checkout.event
        racer = checkout.racer

        if checkout.is_captured:
            regs = list(
                EventRegistration.objects(event=event, racer=racer, payment=checkout)
            )
            return {
                "status": "already_captured",
                "paypal_order_id": paypal_order_id,
                "registration_ids": [str(r.id) for r in regs],
            }

        controller = EventRegistrationController(event=event)
        capture_result = await controller.capture_paypal_checkout(
            racer=racer,
            paypal_order_id=paypal_order_id,
            paypal_service=paypal_service or PayPalService(),
        )

        if not capture_result.get("success"):
            err = capture_result.get("error") or "Capture failed"
            raise ValueError(err)

        AdminRegistrationCheckoutService._finalize_admin_registrations(
            event=event,
            racer=racer,
            checkout=checkout,
            payment_method="paypal",
        )

        regs = list(
            EventRegistration.objects(event=event, racer=racer, payment=checkout)
        )
        return {
            "status": "captured",
            "paypal_order_id": paypal_order_id,
            "registration_ids": [str(r.id) for r in regs],
        }

    @staticmethod
    def _finalize_admin_registrations(
        *,
        event: Event,
        racer: Racer,
        checkout: PayPalCheckout | None,
        payment_method: str,
    ) -> None:
        if not checkout:
            return
        qs = EventRegistration.objects(event=event, racer=racer, payment=checkout)
        for reg in qs:
            reg.registration_source = "admin"
            reg.admin_payment_method = payment_method
            reg.save()
