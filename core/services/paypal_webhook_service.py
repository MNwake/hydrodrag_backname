"""Process PayPal webhooks to finalize checkouts when the mobile app never captures."""

from __future__ import annotations

import logging

from core.models.paypal import PayPalCheckout
from core.services.paypal_admin_capture_service import finalize_uncaptured_checkout

logger = logging.getLogger(__name__)

_AUTO_CAPTURE_EVENTS = frozenset(
    {
        "CHECKOUT.ORDER.APPROVED",
        "CHECKOUT.ORDER.COMPLETED",
        "PAYMENT.CAPTURE.COMPLETED",
    }
)


def extract_paypal_order_id(payload: dict) -> str | None:
    """Best-effort order id from PayPal webhook JSON."""
    resource = payload.get("resource")
    if not isinstance(resource, dict):
        return None

    supplementary = resource.get("supplementary_data")
    if isinstance(supplementary, dict):
        related = supplementary.get("related_ids")
        if isinstance(related, dict):
            order_id = related.get("order_id")
            if order_id:
                return str(order_id)

    for key in ("order_id", "id"):
        val = resource.get(key)
        if val:
            return str(val)

    return None


async def process_paypal_webhook(payload: dict) -> dict:
    """
    When PayPal reports an approved/completed order, capture locally if still pending.
    Returns a small status dict for logging (always non-fatal for the HTTP handler).
    """
    event_type = payload.get("event_type")
    if event_type not in _AUTO_CAPTURE_EVENTS:
        return {"handled": False, "reason": "ignored_event_type", "event_type": event_type}

    order_id = extract_paypal_order_id(payload)
    if not order_id:
        return {"handled": False, "reason": "no_order_id", "event_type": event_type}

    checkout = PayPalCheckout.objects(paypal_order_id=order_id).first()
    if not checkout:
        return {
            "handled": False,
            "reason": "checkout_not_found",
            "event_type": event_type,
            "paypal_order_id": order_id,
        }

    if checkout.is_captured:
        return {
            "handled": True,
            "status": "already_captured",
            "paypal_order_id": order_id,
        }

    try:
        result = await finalize_uncaptured_checkout(
            order_id,
            send_email=True,
        )
        logger.info(
            "PayPal webhook finalized checkout order=%s event=%s result=%s",
            order_id,
            event_type,
            result.get("status"),
        )
        return {
            "handled": True,
            "paypal_order_id": order_id,
            "event_type": event_type,
            **result,
        }
    except ValueError as exc:
        logger.warning(
            "PayPal webhook could not finalize order=%s event=%s: %s",
            order_id,
            event_type,
            exc,
        )
        return {
            "handled": False,
            "reason": str(exc),
            "paypal_order_id": order_id,
            "event_type": event_type,
        }
    except Exception:
        logger.exception(
            "PayPal webhook finalize failed order=%s event=%s",
            order_id,
            event_type,
        )
        return {
            "handled": False,
            "reason": "internal_error",
            "paypal_order_id": order_id,
            "event_type": event_type,
        }
