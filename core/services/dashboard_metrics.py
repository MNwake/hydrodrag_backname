"""
Pure and query-backed helpers for admin dashboard metrics.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any, Literal, Mapping, Sequence

ScopePreset = Literal[
    "current_event",
    "upcoming_events",
    "last_30_days",
    "season",
    "all",
    "auto",
]


@dataclass(frozen=True)
class PricingConfig:
    ihra_membership_price: float = 85.0
    spectator_single_day_price: float = 0.0
    spectator_weekend_price: float = 35.0


@dataclass
class EventSnapshot:
    """Minimal event fields for scope / countdown logic."""

    id: str
    name: str
    start_date: datetime | None
    end_date: datetime | None = None
    event_status: str | None = None


@dataclass
class ScopeResolved:
    preset: str
    label: str
    event_id: str | None = None
    event_ids: list[str] | None = None
    event_name: str | None = None
    date_from: datetime | None = None
    date_to: datetime | None = None

    def registration_filters(self) -> dict[str, Any]:
        f: dict[str, Any] = {}
        if self.event_ids is not None:
            if self.event_ids:
                f["event__in"] = self.event_ids
            else:
                f["id"] = "__no_upcoming_events__"
        elif self.event_id:
            f["event"] = self.event_id
        if self.date_from is not None:
            f["created_at__gte"] = self.date_from
        if self.date_to is not None:
            f["created_at__lte"] = self.date_to
        return f

    def checkout_filters(self) -> dict[str, Any]:
        f: dict[str, Any] = {}
        if self.event_ids is not None:
            if self.event_ids:
                f["event__in"] = self.event_ids
            else:
                f["id"] = "__no_upcoming_events__"
        elif self.event_id:
            f["event"] = self.event_id
        if self.date_from is not None:
            f["created_at__gte"] = self.date_from
        if self.date_to is not None:
            f["created_at__lte"] = self.date_to
        return f

    def ticket_filters(self) -> dict[str, Any]:
        f: dict[str, Any] = {}
        if self.event_ids is not None:
            if self.event_ids:
                f["event__in"] = self.event_ids
            else:
                f["id"] = "__no_upcoming_events__"
        elif self.event_id:
            f["event"] = self.event_id
        if self.date_from is not None:
            f["created_at__gte"] = self.date_from
        if self.date_to is not None:
            f["created_at__lte"] = self.date_to
        return f

    def event_date_filters(self) -> dict[str, Any]:
        """Filters for Event queryset by start_date."""
        f: dict[str, Any] = {}
        if self.date_from is not None:
            f["start_date__gte"] = self.date_from
        if self.date_to is not None:
            f["start_date__lte"] = self.date_to
        return f


@dataclass
class RevenueBreakdown:
    event: float = 0.0
    spectator: float = 0.0
    membership: float = 0.0


@dataclass
class RevenueTotals:
    gross: float = 0.0
    net: float = 0.0
    refunds: float = 0.0
    pending: float = 0.0
    pending_count: int = 0
    captured_count: int = 0
    discounts_given: float = 0.0
    day_pass_revenue: float = 0.0
    weekend_pass_revenue: float = 0.0
    breakdown: RevenueBreakdown = field(default_factory=RevenueBreakdown)


def _ensure_utc(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def season_bounds(now: datetime) -> tuple[datetime, datetime]:
    now = _ensure_utc(now) or datetime.now(timezone.utc)
    start = datetime(now.year, 1, 1, tzinfo=timezone.utc)
    end = datetime(now.year, 12, 31, 23, 59, 59, tzinfo=timezone.utc)
    return start, end


def pick_current_event(
    events: Sequence[EventSnapshot], now: datetime
) -> EventSnapshot | None:
    now = _ensure_utc(now) or datetime.now(timezone.utc)
    current: list[EventSnapshot] = []
    for e in events:
        start = _ensure_utc(e.start_date)
        if not start or start > now:
            continue
        end = _ensure_utc(e.end_date)
        if end is None or end >= now:
            current.append(e)
    if not current:
        return None
    current.sort(key=lambda x: _ensure_utc(x.start_date) or now, reverse=True)
    return current[0]


def pick_next_event(
    events: Sequence[EventSnapshot], now: datetime
) -> EventSnapshot | None:
    upcoming = pick_upcoming_events(events, now)
    return upcoming[0] if upcoming else None


def pick_upcoming_events(
    events: Sequence[EventSnapshot], now: datetime
) -> list[EventSnapshot]:
    now = _ensure_utc(now) or datetime.now(timezone.utc)
    future = [
        e
        for e in events
        if e.start_date
        and (_ensure_utc(e.start_date) or now) > now
        and (e.event_status is None or e.event_status == "posted")
    ]
    future.sort(key=lambda x: _ensure_utc(x.start_date) or now)
    return future


def days_until_event(event: EventSnapshot | None, now: datetime) -> int | None:
    if not event or not event.start_date:
        return None
    start = _ensure_utc(event.start_date)
    now = _ensure_utc(now) or datetime.now(timezone.utc)
    if not start or start <= now:
        return 0
    return (start - now).days


def class_prices_from_event(event: Any | None) -> dict[str, float]:
    if event is None:
        return {}
    prices: dict[str, float] = {}
    for cls in getattr(event, "classes", None) or []:
        if getattr(cls, "is_active", True):
            prices[getattr(cls, "key", "")] = float(getattr(cls, "price", 0) or 0)
    return prices


def decompose_checkout_revenue(
    *,
    class_entries: Mapping[str, Any] | None,
    discount_applied: float,
    purchase_ihra_membership: bool,
    spectator_single_day_passes: int,
    spectator_weekend_passes: int,
    class_prices: Mapping[str, float],
    config: PricingConfig,
    is_captured: bool = True,
    membership_discount: float = 0.0,
) -> RevenueBreakdown:
    """
    Split checkout into event / spectator / membership portions
    using the same pricing rules as registration checkout creation.
    """
    if not is_captured:
        return RevenueBreakdown()

    entries = class_entries or {}
    class_total = sum(
        float(class_prices.get(k, 0)) for k in entries.keys()
    )
    class_portion = max(0.0, round(class_total - float(discount_applied or 0), 2))

    membership_portion = (
        float(config.ihra_membership_price) if purchase_ihra_membership else 0.0
    )
    membership_portion = max(
        0.0, round(membership_portion - float(membership_discount or 0), 2)
    )
    spectator_portion = round(
        (spectator_single_day_passes or 0)
        * float(config.spectator_single_day_price)
        + (spectator_weekend_passes or 0) * float(config.spectator_weekend_price),
        2,
    )

    return RevenueBreakdown(
        event=class_portion,
        spectator=spectator_portion,
        membership=membership_portion,
    )


def checkout_to_decompose_kwargs(
    checkout: Any, class_prices: Mapping[str, float]
) -> dict[str, Any]:
    return {
        "class_entries": getattr(checkout, "class_entries", None) or {},
        "discount_applied": float(getattr(checkout, "discount_applied", 0) or 0),
        "purchase_ihra_membership": bool(
            getattr(checkout, "purchase_ihra_membership", False)
        ),
        "spectator_single_day_passes": int(
            getattr(checkout, "spectator_single_day_passes", 0) or 0
        ),
        "spectator_weekend_passes": int(
            getattr(checkout, "spectator_weekend_passes", 0) or 0
        ),
        "class_prices": class_prices,
        "is_captured": bool(getattr(checkout, "is_captured", False)),
        "membership_discount": float(
            getattr(checkout, "membership_discount", 0) or 0
        ),
    }


def aggregate_revenue(
    checkouts: Sequence[Any],
    config: PricingConfig,
    event_by_id: Mapping[str, Any] | None = None,
    refunds: float = 0.0,
) -> RevenueTotals:
    event_by_id = event_by_id or {}
    totals = RevenueTotals(refunds=refunds)
    breakdown = RevenueBreakdown()

    for checkout in checkouts:
        amount = float(getattr(checkout, "total_amount", 0) or 0)
        captured = bool(getattr(checkout, "is_captured", False))

        if captured:
            totals.captured_count += 1
            totals.gross += amount
            totals.discounts_given += float(
                getattr(checkout, "discount_applied", 0) or 0
            ) + float(getattr(checkout, "membership_discount", 0) or 0)
            event_id = None
            ev = getattr(checkout, "event", None)
            if ev is not None:
                event_id = str(getattr(ev, "id", ev))
            event_doc = event_by_id.get(event_id) if event_id else None
            prices = class_prices_from_event(event_doc)
            kwargs = checkout_to_decompose_kwargs(checkout, prices)
            part = decompose_checkout_revenue(config=config, **kwargs)
            breakdown.event += part.event
            breakdown.spectator += part.spectator
            breakdown.membership += part.membership
            day_n = int(getattr(checkout, "spectator_single_day_passes", 0) or 0)
            wk_n = int(getattr(checkout, "spectator_weekend_passes", 0) or 0)
            totals.day_pass_revenue += day_n * float(config.spectator_single_day_price)
            totals.weekend_pass_revenue += wk_n * float(
                config.spectator_weekend_price
            )
        # Uncaptured checkouts are abandoned/incomplete PayPal attempts, not pending revenue.

    totals.breakdown = RevenueBreakdown(
        event=round(breakdown.event, 2),
        spectator=round(breakdown.spectator, 2),
        membership=round(breakdown.membership, 2),
    )
    totals.gross = round(totals.gross, 2)
    totals.pending = round(totals.pending, 2)
    totals.discounts_given = round(totals.discounts_given, 2)
    totals.day_pass_revenue = round(totals.day_pass_revenue, 2)
    totals.weekend_pass_revenue = round(totals.weekend_pass_revenue, 2)
    totals.net = round(max(0.0, totals.gross - refunds), 2)
    return totals


def count_tickets_by_category(tickets: Sequence[Any]) -> dict[str, int]:
    from core.services.ticket_attendee import read_attendee_category

    counts = {"spectator": 0, "vendor": 0, "sponsor": 0, "vip": 0}
    for t in tickets:
        cat = read_attendee_category(t)
        counts[cat] = counts.get(cat, 0) + 1
    return counts


def registrations_per_event_from_rows(
    registrations: Sequence[Any],
) -> list[dict[str, Any]]:
    buckets: dict[str, dict[str, Any]] = {}
    for reg in registrations:
        ev = getattr(reg, "event", None)
        if not ev:
            continue
        eid = str(getattr(ev, "id", ev))
        if eid not in buckets:
            buckets[eid] = {
                "event_id": eid,
                "event_name": getattr(ev, "name", eid),
                "count": 0,
            }
        buckets[eid]["count"] += 1
    return sorted(buckets.values(), key=lambda x: x["count"], reverse=True)


def racer_vs_attendee_chart(
    *,
    racer_entries: int,
    ticket_counts: dict[str, int],
) -> list[dict[str, Any]]:
    return [
        {"category": "Racer registrations", "count": racer_entries},
        {"category": "Spectator passes", "count": ticket_counts.get("spectator", 0)},
        {"category": "Vendor passes", "count": ticket_counts.get("vendor", 0)},
        {"category": "Sponsor passes", "count": ticket_counts.get("sponsor", 0)},
        {"category": "VIP passes", "count": ticket_counts.get("vip", 0)},
    ]


def count_unique_racers_from_ids(racer_ids: Sequence[Any]) -> int:
    return len({str(r) for r in racer_ids if r is not None})


def registrations_by_class_from_rows(
    rows: Sequence[Mapping[str, Any]],
) -> list[dict[str, Any]]:
    """Aggregate registration rows into by-class counts."""
    buckets: dict[str, dict[str, Any]] = {}
    for row in rows:
        key = str(row.get("class_key") or "")
        if key not in buckets:
            buckets[key] = {
                "class_key": key,
                "class_name": row.get("class_name") or key,
                "count": 0,
            }
        buckets[key]["count"] += 1
    result = sorted(buckets.values(), key=lambda x: x["count"], reverse=True)
    return result


def registrations_over_time_from_rows(
    rows: Sequence[Mapping[str, Any]],
) -> list[dict[str, Any]]:
    buckets: dict[str, int] = {}
    for row in rows:
        created = row.get("created_at")
        if isinstance(created, datetime):
            period = created.strftime("%Y-%m")
        elif isinstance(created, str) and len(created) >= 7:
            period = created[:7]
        else:
            continue
        buckets[period] = buckets.get(period, 0) + 1
    return [
        {"period": p, "count": c}
        for p, c in sorted(buckets.items())
    ]


def payment_status_breakdown(
    checkouts: Sequence[Any],
) -> list[dict[str, Any]]:
    captured = 0
    incomplete = 0
    abandoned = 0
    for c in checkouts:
        amount = float(getattr(c, "total_amount", 0) or 0)
        if getattr(c, "is_captured", False):
            captured += 1
        elif amount > 0:
            incomplete += 1
        else:
            abandoned += 1
    return [
        {"status": "captured", "count": captured},
        {"status": "incomplete", "count": incomplete},
        {"status": "abandoned", "count": abandoned},
    ]


def pass_counts_from_tickets(
    tickets: Sequence[Any],
) -> dict[str, int]:
    from core.services.ticket_attendee import read_attendee_category

    issued_day = 0
    issued_weekend = 0
    paid_day = 0
    paid_weekend = 0
    for t in tickets:
        if read_attendee_category(t) != "spectator":
            continue
        tt = getattr(t, "ticket_type", None)
        payment = getattr(t, "payment", None)
        is_paid = payment is not None and bool(
            getattr(payment, "is_captured", False)
        )
        if tt == "single_day":
            issued_day += 1
            if is_paid:
                paid_day += 1
        elif tt == "weekend":
            issued_weekend += 1
            if is_paid:
                paid_weekend += 1
    return {
        "day_passes_issued": issued_day,
        "weekend_passes_issued": issued_weekend,
        "day_passes_paid": paid_day,
        "weekend_passes_paid": paid_weekend,
    }


def resolve_scope(
    *,
    scope: ScopePreset,
    event_id: str | None,
    events: Sequence[EventSnapshot],
    now: datetime,
    explicit_event_name: str | None = None,
) -> ScopeResolved:
    now = _ensure_utc(now) or datetime.now(timezone.utc)
    preset = scope if scope != "auto" else "auto"

    current = pick_current_event(events, now)

    if preset == "auto":
        # Default dashboard view: aggregate across all events (or all-time for one
        # selected event). Use current_event / upcoming_events presets explicitly
        # when operators want a single live event or all future events only.
        preset = "all"

    resolved_event_id = event_id
    resolved_event_name = explicit_event_name
    date_from: datetime | None = None
    date_to: datetime | None = None

    if preset == "current_event":
        if event_id:
            target = next((e for e in events if e.id == event_id), None)
        else:
            target = current
        if target:
            resolved_event_id = target.id
            resolved_event_name = target.name
        label = f"Current event: {resolved_event_name or 'None'}"
    elif preset == "upcoming_events":
        upcoming_list = pick_upcoming_events(events, now)
        if event_id:
            target = next((e for e in upcoming_list if e.id == event_id), None)
            if target:
                resolved_event_id = target.id
                resolved_event_name = target.name
                event_ids = [target.id]
            else:
                event_ids = []
                resolved_event_id = None
                resolved_event_name = None
        else:
            event_ids = [e.id for e in upcoming_list]
            resolved_event_id = None
            resolved_event_name = None
        if event_ids:
            label = f"Upcoming events ({len(event_ids)})"
        else:
            label = "Upcoming events: none"
        return ScopeResolved(
            preset=preset,
            label=label,
            event_id=resolved_event_id,
            event_ids=event_ids,
            event_name=resolved_event_name,
            date_from=date_from,
            date_to=date_to,
        )
    elif preset == "last_30_days":
        date_from = now - timedelta(days=30)
        date_to = now
        if resolved_event_id and resolved_event_name:
            label = f"Last 30 days — {resolved_event_name}"
        else:
            label = "Last 30 days — all events"
    elif preset == "season":
        date_from, date_to = season_bounds(now)
        if resolved_event_id and resolved_event_name:
            label = f"This season ({now.year}) — {resolved_event_name}"
        else:
            label = f"This season ({now.year}) — all events"
    else:
        preset = "all"
        if resolved_event_id and resolved_event_name:
            label = f"All time — {resolved_event_name}"
        else:
            label = "All time — all events"

    return ScopeResolved(
        preset=preset,
        label=label,
        event_id=resolved_event_id,
        event_name=resolved_event_name,
        date_from=date_from,
        date_to=date_to,
    )


def avg_revenue_per_racer(
    event_revenue: float, unique_racers: int
) -> float | None:
    if unique_racers <= 0:
        return None
    return round(event_revenue / unique_racers, 2)


def count_upcoming_events(
    events: Sequence[EventSnapshot], now: datetime, scope: ScopeResolved
) -> int:
    if scope.event_ids is not None:
        return len(scope.event_ids)
    now = _ensure_utc(now) or datetime.now(timezone.utc)
    count = 0
    for e in events:
        if e.event_status not in (None, "posted"):
            continue
        start = _ensure_utc(e.start_date)
        if not start or start <= now:
            continue
        if scope.date_from and start < scope.date_from:
            continue
        if scope.date_to and start > scope.date_to:
            continue
        count += 1
    return count


def count_events_in_scope(
    events: Sequence[EventSnapshot], scope: ScopeResolved
) -> int:
    if scope.event_ids is not None:
        return len(scope.event_ids)
    if scope.event_id:
        return 1
    n = 0
    for e in events:
        start = _ensure_utc(e.start_date)
        if scope.date_from and start and start < scope.date_from:
            continue
        if scope.date_to and start and start > scope.date_to:
            continue
        n += 1
    return n
