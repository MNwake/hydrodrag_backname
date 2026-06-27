"""Admin and automatic finalization of PayPal checkouts left uncaptured by the mobile app."""

from __future__ import annotations

import logging

from core.config.settings import Settings
from core.controllers.registration_controller import EventRegistrationController
from core.models.paypal import PayPalCheckout
from core.services.admin_registration_checkout_service import AdminRegistrationCheckoutService
from core.services.shirt_checkout_service import ShirtCheckoutService
from core.services.spectator_checkout_service import SpectatorCheckoutService
from utils.paypal_service import PayPalService

logger = logging.getLogger(__name__)


async def admin_capture_checkout(
    *,
    paypal_order_id: str,
    send_email: bool = True,
    staff_verified: bool = False,
    paypal_service: PayPalService | None = None,
    email_service=None,
    settings: Settings | None = None,
) -> dict:
    """
    Capture payment with PayPal (idempotent if already completed) and create
    tickets / registrations / shirt orders when the app never called capture.
    """
    return await finalize_uncaptured_checkout(
        paypal_order_id,
        send_email=send_email,
        staff_verified=staff_verified,
        paypal_service=paypal_service,
        email_service=email_service,
        settings=settings,
    )


async def finalize_uncaptured_checkout(
    paypal_order_id: str,
    *,
    send_email: bool = True,
    staff_verified: bool = False,
    paypal_service: PayPalService | None = None,
    email_service=None,
    settings: Settings | None = None,
) -> dict:
    checkout = PayPalCheckout.objects(paypal_order_id=paypal_order_id).first()
    if not checkout:
        raise ValueError("Checkout not found")

    if checkout.is_captured:
        return {"status": "already_captured", "paypal_order_id": paypal_order_id}

    checkout_type = (getattr(checkout, "checkout_type", None) or "").strip()
    paypal = paypal_service or PayPalService()

    if checkout_type in ("spectator", "spectator_admin"):
        from utils.email_service import EmailService
        from utils.dependencies import settings as default_settings

        cfg = settings or default_settings
        email = email_service or EmailService(cfg)
        return await SpectatorCheckoutService.capture_checkout(
            paypal_order_id=paypal_order_id,
            mobile=False,
            send_admin_ticket_email=send_email,
            skip_paypal_capture=staff_verified,
            paypal_service=paypal,
            email_service=email,
            settings=cfg,
        )

    if checkout_type == "shirt":
        return await ShirtCheckoutService.capture_checkout(
            paypal_order_id=paypal_order_id,
            created_by="auto",
            paypal_service=paypal,
        )

    if checkout_type == "admin_registration":
        return await AdminRegistrationCheckoutService.capture_checkout(
            paypal_order_id=paypal_order_id,
            paypal_service=paypal,
        )

    if checkout.racer and checkout.event:
        controller = EventRegistrationController(event=checkout.event)
        result = await controller.capture_paypal_checkout(
            racer=checkout.racer,
            paypal_order_id=paypal_order_id,
            paypal_service=paypal,
        )
        if not result.get("success"):
            raise ValueError(result.get("error") or "Capture failed")
        return {
            "status": "captured",
            "paypal_order_id": paypal_order_id,
            "registrations_written": result.get("registrations_written"),
        }

    raise ValueError(f"Unsupported checkout type: {checkout_type or 'unknown'}")
