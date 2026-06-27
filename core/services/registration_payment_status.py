"""Derive registration payment status from reg + linked checkout (admin reporting)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Literal, Mapping

from core.services.dashboard_metrics import (
    PricingConfig,
    class_prices_from_event,
    decompose_checkout_revenue,
)

PaymentStatusLabel = Literal[
    "pending",
    "paid",
    "free",
    "discounted",
    "promo",
    "complimentary",
    "manual",
    "refunded",
]


@dataclass
class RegistrationPaymentInfo:
    payment_status: str
    payment_status_label: str
    amount_collected: float
    list_price: float
    discount_applied: float
    promo_code: str | None


def _checkout(reg: Any) -> Any | None:
    return getattr(reg, "payment", None)


def _admin_method(reg: Any) -> str | None:
    raw = getattr(reg, "admin_payment_method", None)
    return str(raw).lower() if raw else None


def _registration_source(reg: Any) -> str:
    return str(getattr(reg, "registration_source", None) or "mobile").lower()


def resolve_registration_payment_info(
    reg: Any,
    *,
    config: PricingConfig | None = None,
    event: Any | None = None,
) -> RegistrationPaymentInfo:
    """
    Compute display status for admin UI. Mobile `is_paid` alone is not sufficient.
    """
    config = config or PricingConfig()
    list_price = float(getattr(reg, "price", 0) or 0)
    checkout = _checkout(reg)
    admin_method = _admin_method(reg)
    source = _registration_source(reg)

    discount_applied = 0.0
    promo_code = None
    amount_collected = 0.0
    captured = False
    total_amount = 0.0
    class_portion = 0.0

    if checkout is not None:
        discount_applied = float(getattr(checkout, "discount_applied", 0) or 0)
        promo_code = getattr(checkout, "promo_code", None) or None
        total_amount = float(getattr(checkout, "total_amount", 0) or 0)
        captured = bool(getattr(checkout, "is_captured", False))
        ev = event or getattr(reg, "event", None) or getattr(checkout, "event", None)
        prices = class_prices_from_event(ev)
        part = decompose_checkout_revenue(
            class_entries=getattr(checkout, "class_entries", None) or {reg.class_key: "x"},
            discount_applied=discount_applied,
            purchase_ihra_membership=False,
            spectator_single_day_passes=0,
            spectator_weekend_passes=0,
            class_prices=prices if prices else {getattr(reg, "class_key", ""): list_price},
            config=config,
            is_captured=captured,
        )
        class_portion = part.event
        if captured:
            amount_collected = class_portion

    status, label = _classify(
        reg=reg,
        checkout=checkout,
        is_paid=bool(getattr(reg, "is_paid", False)),
        captured=captured,
        total_amount=total_amount,
        class_portion=class_portion,
        list_price=list_price,
        discount_applied=discount_applied,
        promo_code=promo_code,
        admin_method=admin_method,
        source=source,
    )

    return RegistrationPaymentInfo(
        payment_status=status,
        payment_status_label=label,
        amount_collected=round(amount_collected, 2),
        list_price=round(list_price, 2),
        discount_applied=round(discount_applied, 2),
        promo_code=promo_code,
    )


def _classify(
    *,
    reg: Any,
    checkout: Any | None,
    is_paid: bool,
    captured: bool,
    total_amount: float,
    class_portion: float,
    list_price: float,
    discount_applied: float,
    promo_code: str | None,
    admin_method: str | None,
    source: str,
) -> tuple[str, str]:
    order_id = ""
    if checkout is not None:
        order_id = str(getattr(checkout, "paypal_order_id", "") or "")
    if admin_method == "complimentary" or order_id.startswith("COMP-"):
        return "complimentary", "Complimentary"
    if admin_method in ("cash", "check") or order_id.startswith("MANUAL-"):
        label = admin_method.title() if admin_method in ("cash", "check") else "Manual"
        return "manual", f"Manual ({label})"
    if not is_paid:
        return "pending", "Pending"
    if not captured:
        return "pending", "Pending payment"
    if total_amount <= 0 or class_portion <= 0:
        if promo_code:
            return "promo", "Promo (free)"
        return "free", "Free"
    if discount_applied > 0 and class_portion < list_price:
        if promo_code:
            return "discounted", f"Discounted ({promo_code})"
        return "discounted", "Discounted"
    if promo_code:
        return "promo", f"Promo ({promo_code})"
    return "paid", "Paid"


def payment_status_display(status: str) -> str:
    labels: Mapping[str, str] = {
        "pending": "Pending",
        "paid": "Paid",
        "free": "Free",
        "discounted": "Discounted",
        "promo": "Promo",
        "complimentary": "Complimentary",
        "manual": "Manual",
        "refunded": "Refunded",
    }
    return labels.get(status, status.title())
