"""Structured logging for PayPal checkout lifecycle transitions."""

from __future__ import annotations

import json
import logging
from typing import Any

from core.models.paypal import PayPalCheckout

logger = logging.getLogger(__name__)


def _checkout_context(checkout: PayPalCheckout) -> dict[str, Any]:
    event_id = None
    racer_id = None
    if checkout.event:
        event_id = str(checkout.event.id)
    if checkout.racer:
        racer_id = str(checkout.racer.id)
    return {
        "payment_id": checkout.payment_id,
        "paypal_order_id": checkout.paypal_order_id,
        "event_id": event_id,
        "racer_id": racer_id,
        "payment_type": checkout.payment_type,
    }


def log_payment_transition(
    checkout: PayPalCheckout,
    *,
    status_before: str | None,
    status_after: str,
    source: str,
    detail: str | None = None,
    extra: dict[str, Any] | None = None,
) -> None:
    payload = {
        "event": "payment_status_transition",
        **_checkout_context(checkout),
        "status_before": status_before,
        "status_after": status_after,
        "source": source,
    }
    if detail:
        payload["detail"] = detail
    if extra:
        payload.update(extra)
    logger.info(json.dumps(payload, default=str))
