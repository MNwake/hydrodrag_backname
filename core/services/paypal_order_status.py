"""Helpers for interpreting PayPal Checkout order API responses."""

from __future__ import annotations

PAYPAL_COMPLETED_CAPTURE_STATUSES = frozenset(
    {"COMPLETED", "PARTIALLY_REFUNDED", "REFUNDED"}
)

PAYPAL_FAILURE_ORDER_STATUSES = frozenset({"VOIDED", "CANCELLED", "DENIED"})


def paypal_order_status(order: dict) -> str:
    return str(order.get("status") or "").upper()


def paypal_order_has_capture(order: dict) -> bool:
    for unit in order.get("purchase_units") or []:
        payments = unit.get("payments") or {}
        if payments.get("captures"):
            return True
    return False


def paypal_order_has_pending_capture(order: dict) -> bool:
    for unit in order.get("purchase_units") or []:
        payments = unit.get("payments") or {}
        for capture in payments.get("captures") or []:
            if str(capture.get("status") or "").upper() == "PENDING":
                return True
    return False


def paypal_order_is_completed(order: dict) -> bool:
    if paypal_order_status(order) == "COMPLETED":
        return True
    for unit in order.get("purchase_units") or []:
        payments = unit.get("payments") or {}
        for capture in payments.get("captures") or []:
            if str(capture.get("status") or "").upper() in PAYPAL_COMPLETED_CAPTURE_STATUSES:
                return True
    return False


def paypal_order_is_abandonable_created(order: dict) -> bool:
    """True when PayPal still shows CREATED with no capture activity."""
    if paypal_order_status(order) != "CREATED":
        return False
    if paypal_order_has_capture(order):
        return False
    if paypal_order_has_pending_capture(order):
        return False
    return True
