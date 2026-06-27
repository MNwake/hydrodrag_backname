"""PayPal checkout flow for admin-initiated shirt sales."""

from __future__ import annotations

from core.models.event import Event
from core.models.paypal import PayPalCheckout
from core.models.racer import Racer
from core.models.shirt_order import SHIRT_SIZES, ShirtOrder
from utils import utcnow
from utils.paypal_service import PayPalService


class ShirtCheckoutService:
    @staticmethod
    async def create_checkout(
        *,
        event_id: str | None,
        purchaser_name: str,
        shirt_size: str,
        quantity: int,
        unit_price: float,
        notes: str | None = None,
        racer_id: str | None = None,
        return_url: str,
        cancel_url: str,
        paypal_service: PayPalService | None = None,
    ) -> dict:
        if shirt_size not in SHIRT_SIZES:
            raise ValueError(f"shirt_size must be one of {SHIRT_SIZES}")

        event = None
        if event_id:
            event = Event.objects(id=event_id).first()
            if not event:
                raise ValueError("Event not found")

        racer = None
        if racer_id:
            racer = Racer.objects(id=racer_id).first()

        total = round(float(quantity) * float(unit_price), 2)
        if total <= 0:
            raise ValueError("Total must be greater than zero")

        paypal = paypal_service or PayPalService()
        order = await paypal.create_order(
            amount=total,
            return_url=return_url,
            cancel_url=cancel_url,
            metadata={
                "type": "shirt",
                "reference_id": str(event.id) if event else "shirt",
            },
        )

        approval_url = next(
            link["href"] for link in order["links"] if link["rel"] == "approve"
        )

        checkout = PayPalCheckout(
            paypal_order_id=order["id"],
            checkout_type="shirt",
            event=event,
            racer=racer,
            purchaser_name=purchaser_name.strip(),
            shirt_size=shirt_size,
            shirt_quantity=quantity,
            shirt_unit_price=unit_price,
            shirt_notes=notes,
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
    async def capture_checkout(
        *,
        paypal_order_id: str,
        created_by: str | None = None,
        paypal_service: PayPalService | None = None,
    ) -> dict:
        checkout = PayPalCheckout.objects(
            paypal_order_id=paypal_order_id,
            checkout_type="shirt",
        ).first()
        if not checkout:
            raise ValueError("Shirt checkout not found")

        existing = ShirtOrder.objects(payment=checkout).first()
        if checkout.is_captured and existing:
            return {
                "status": "already_captured",
                "shirt_order_id": str(existing.id),
                "paypal_order_id": paypal_order_id,
            }

        locked = PayPalCheckout.objects(
            id=checkout.id,
            is_captured=False,
            capture_processing__ne=True,
        ).modify(new=True, set__capture_processing=True)
        if not locked:
            refreshed = PayPalCheckout.objects(id=checkout.id).first()
            if refreshed and refreshed.is_captured:
                existing = ShirtOrder.objects(payment=refreshed).first()
                return {
                    "status": "already_captured",
                    "shirt_order_id": str(existing.id) if existing else None,
                    "paypal_order_id": paypal_order_id,
                }
            raise ValueError("Checkout is currently being processed")

        checkout = locked
        try:
            paypal = paypal_service or PayPalService()
            await paypal.capture_order(order_id=paypal_order_id)

            shirt_order = ShirtOrder(
                event=checkout.event,
                purchaser_name=checkout.purchaser_name or "Unknown",
                racer=checkout.racer,
                shirt_size=checkout.shirt_size,
                quantity=int(checkout.shirt_quantity or 1),
                unit_price=float(checkout.shirt_unit_price or 0),
                notes=checkout.shirt_notes,
                created_by=created_by or "paypal",
                payment=checkout,
            )
            shirt_order.save()

            checkout.is_captured = True
            checkout.captured_at = utcnow()
            checkout.save()

            return {
                "status": "captured",
                "shirt_order_id": str(shirt_order.id),
                "paypal_order_id": paypal_order_id,
            }
        finally:
            PayPalCheckout.objects(id=checkout.id).update(
                set__capture_processing=False,
            )
