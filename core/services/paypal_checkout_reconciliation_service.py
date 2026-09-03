"""Reconcile non-terminal PayPal checkouts against PayPal order state."""

from __future__ import annotations

import logging
from typing import Any

import httpx

from core.config.settings import Settings
from core.constants.payment_status import (
    NON_ABANDONABLE_LOCAL_STATUSES,
    TERMINAL_STATUSES,
    PaymentStatus,
)
from core.models.paypal import PayPalCheckout
from core.services.mobile_payment_orchestrator import transition_checkout
from core.services.paypal_admin_capture_service import finalize_uncaptured_checkout
from core.services.paypal_order_status import (
    PAYPAL_FAILURE_ORDER_STATUSES,
    paypal_order_is_abandonable_created,
    paypal_order_is_completed,
    paypal_order_status,
)
from utils import coerce_utc_aware, utcnow
from utils.dependencies import settings as default_settings
from utils.paypal_service import PayPalService

logger = logging.getLogger(__name__)


def is_actionable_pending_checkout(checkout: PayPalCheckout) -> bool:
    """Uncaptured checkout that staff may still need to act on."""
    if checkout.is_captured:
        return False
    return checkout.effective_status() not in TERMINAL_STATUSES


def checkout_needs_reconciliation(checkout: PayPalCheckout) -> bool:
    if checkout.is_captured:
        return False
    if checkout.capture_processing:
        return False
    return checkout.effective_status() not in TERMINAL_STATUSES


def _checkout_age_minutes(checkout: PayPalCheckout, *, now) -> float | None:
    created_at = coerce_utc_aware(checkout.created_at)
    if not created_at:
        return None
    return (now - created_at).total_seconds() / 60.0


def _map_paypal_failure_status(paypal_status: str) -> str:
    if paypal_status == "VOIDED":
        return PaymentStatus.CANCELED
    return PaymentStatus.FAILED


async def reconcile_checkout(
    checkout: PayPalCheckout,
    *,
    paypal_service: PayPalService | None = None,
    settings: Settings | None = None,
) -> dict[str, Any]:
    """
    Query PayPal for one checkout and update local state or finalize payment.
    Idempotent: safe to call repeatedly.
    """
    cfg = settings or default_settings
    paypal = paypal_service or PayPalService()
    order_id = checkout.paypal_order_id

    if not checkout_needs_reconciliation(checkout):
        return {"paypal_order_id": order_id, "action": "skipped", "reason": "terminal"}

    try:
        order = await paypal.get_order(order_id=order_id)
    except httpx.HTTPStatusError as exc:
        if exc.response.status_code == 404:
            return await _reconcile_missing_paypal_order(
                checkout,
                settings=cfg,
            )
        logger.warning(
            "PayPal reconciliation query failed order=%s status=%s",
            order_id,
            exc.response.status_code,
        )
        return {
            "paypal_order_id": order_id,
            "action": "error",
            "reason": f"paypal_http_{exc.response.status_code}",
        }
    except (httpx.TimeoutException, httpx.NetworkError) as exc:
        logger.warning("PayPal reconciliation network error order=%s: %s", order_id, exc)
        return {"paypal_order_id": order_id, "action": "error", "reason": "paypal_network"}

    if paypal_order_is_completed(order):
        try:
            result = await finalize_uncaptured_checkout(
                order_id,
                send_email=True,
                paypal_service=paypal,
                settings=cfg,
            )
            return {
                "paypal_order_id": order_id,
                "action": "finalized",
                "paypal_status": paypal_order_status(order),
                **result,
            }
        except ValueError as exc:
            logger.warning(
                "PayPal reconciliation finalize failed order=%s: %s",
                order_id,
                exc,
            )
            return {
                "paypal_order_id": order_id,
                "action": "finalize_failed",
                "reason": str(exc),
            }

    paypal_status = paypal_order_status(order)
    if paypal_status in PAYPAL_FAILURE_ORDER_STATUSES:
        new_status = _map_paypal_failure_status(paypal_status)
        transition_checkout(
            checkout,
            new_status,
            source="reconciliation",
            detail=f"PayPal order status={paypal_status}",
        )
        return {
            "paypal_order_id": order_id,
            "action": "status_updated",
            "status": new_status,
            "paypal_status": paypal_status,
        }

    if paypal_order_is_abandonable_created(order):
        local_status = checkout.effective_status()
        if local_status in NON_ABANDONABLE_LOCAL_STATUSES:
            return {
                "paypal_order_id": order_id,
                "action": "unchanged",
                "paypal_status": paypal_status,
                "local_status": local_status,
                "reason": "actively_processing",
            }
        age_minutes = _checkout_age_minutes(checkout, now=utcnow())
        timeout = cfg.paypal_checkout_abandon_timeout_minutes
        if age_minutes is not None and age_minutes >= timeout:
            transition_checkout(
                checkout,
                PaymentStatus.ABANDONED,
                source="reconciliation",
                detail=f"PayPal order CREATED for {age_minutes:.0f}m (timeout={timeout}m)",
            )
            return {
                "paypal_order_id": order_id,
                "action": "abandoned",
                "paypal_status": paypal_status,
            }

    return {
        "paypal_order_id": order_id,
        "action": "unchanged",
        "paypal_status": paypal_status,
        "local_status": checkout.effective_status(),
    }


async def _reconcile_missing_paypal_order(
    checkout: PayPalCheckout,
    *,
    settings: Settings,
) -> dict[str, Any]:
    """PayPal no longer has the order (expired or wrong environment)."""
    age_minutes = _checkout_age_minutes(checkout, now=utcnow())
    timeout = settings.paypal_checkout_abandon_timeout_minutes
    if age_minutes is not None and age_minutes >= timeout:
        transition_checkout(
            checkout,
            PaymentStatus.CANCELED,
            source="reconciliation",
            detail="PayPal order not found",
        )
        return {
            "paypal_order_id": checkout.paypal_order_id,
            "action": "canceled",
            "reason": "paypal_not_found",
        }
    return {
        "paypal_order_id": checkout.paypal_order_id,
        "action": "unchanged",
        "reason": "paypal_not_found_within_timeout",
    }


async def reconcile_paypal_checkouts(
    *,
    paypal_service: PayPalService | None = None,
    settings: Settings | None = None,
    batch_size: int = 200,
) -> dict[str, Any]:
    """
    Reconcile all non-terminal, uncaptured PayPal checkouts.
    Returns aggregate counts for logging and monitoring.
    """
    cfg = settings or default_settings
    paypal = paypal_service or PayPalService()

    candidates = (
        PayPalCheckout.objects(is_captured=False, capture_processing__ne=True)
        .order_by("created_at")
        .limit(batch_size)
    )

    counts: dict[str, int] = {
        "examined": 0,
        "skipped": 0,
        "finalized": 0,
        "abandoned": 0,
        "expired": 0,
        "status_updated": 0,
        "unchanged": 0,
        "errors": 0,
    }

    for checkout in candidates:
        if not checkout_needs_reconciliation(checkout):
            counts["skipped"] += 1
            continue

        counts["examined"] += 1
        result = await reconcile_checkout(
            checkout,
            paypal_service=paypal,
            settings=cfg,
        )
        action = result.get("action", "unchanged")
        if action == "finalized":
            counts["finalized"] += 1
        elif action == "abandoned":
            counts["abandoned"] += 1
        elif action == "canceled":
            counts["status_updated"] += 1
        elif action == "expired":
            counts["expired"] += 1
        elif action == "status_updated":
            counts["status_updated"] += 1
        elif action in ("error", "finalize_failed"):
            counts["errors"] += 1
        elif action == "skipped":
            counts["skipped"] += 1
        else:
            counts["unchanged"] += 1

    if any(counts[k] for k in ("examined", "finalized", "abandoned", "expired", "status_updated")):
        logger.info("PayPal checkout reconciliation: %s", counts)

    return counts
