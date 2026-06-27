"""Shirt order aggregation for admin reporting."""

from __future__ import annotations

from typing import Any, Sequence

from core.models.shirt_order import SHIRT_SIZES


def summarize_shirt_orders(orders: Sequence[Any]) -> dict[str, Any]:
    by_size = {s: 0 for s in SHIRT_SIZES}
    total_qty = 0
    total_revenue = 0.0
    for o in orders:
        size = getattr(o, "shirt_size", None) or "M"
        qty = int(getattr(o, "quantity", 1) or 1)
        price = float(getattr(o, "unit_price", 0) or 0)
        by_size[size] = by_size.get(size, 0) + qty
        total_qty += qty
        total_revenue += price * qty
    return {
        "total_orders": len(orders),
        "total_quantity": total_qty,
        "total_revenue": round(total_revenue, 2),
        "by_size": by_size,
    }
