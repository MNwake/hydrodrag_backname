"""Admin dashboard summary aggregation."""

from __future__ import annotations

from typing import Literal

from mongoengine.errors import DoesNotExist, FieldDoesNotExist

from core.models.event import Event
from core.models.hydrodrags import HydroDragsConfig
from core.models.paypal import PayPalCheckout
from core.models.registration import EventRegistration
from core.models.shirt_order import ShirtOrder
from core.models.spectator_ticket import SpectatorTicket
from core.services.dashboard_metrics import (
    EventSnapshot,
    PricingConfig,
    aggregate_revenue,
    avg_revenue_per_racer,
    count_events_in_scope,
    count_tickets_by_category,
    count_upcoming_events,
    days_until_event,
    pass_counts_from_tickets,
    payment_status_breakdown,
    pick_current_event,
    pick_next_event,
    racer_vs_attendee_chart,
    registrations_by_class_from_rows,
    registrations_over_time_from_rows,
    registrations_per_event_from_rows,
    resolve_scope,
)
from core.services.registration_payment_status import (
    resolve_registration_payment_info,
)
from core.services.shirt_order_service import summarize_shirt_orders
from server.base_models.dashboard import (
    CategoryCountItem,
    ClassCountItem,
    ClassFillItem,
    DashboardAttendeeCounts,
    DashboardEventOverview,
    DashboardEventRef,
    DashboardPayments,
    DashboardRecentPayment,
    DashboardRecentRegistration,
    DashboardRegistrations,
    DashboardRevenue,
    DashboardScopeMeta,
    DashboardShirts,
    DashboardSpectators,
    DashboardSummaryResponse,
    EventRegistrationCountItem,
    PaymentStatusItem,
    PeriodCountItem,
    RevenueBySourceItem,
)
from utils import utcnow

ScopePreset = Literal[
    "current_event",
    "upcoming_events",
    "last_30_days",
    "season",
    "all",
    "auto",
]


def _event_snapshot(event: Event) -> EventSnapshot:
    return EventSnapshot(
        id=str(event.id),
        name=event.name,
        start_date=event.start_date,
        end_date=event.end_date,
        event_status=event.effective_event_status,
    )


def _event_ref(event: Event | None) -> DashboardEventRef | None:
    if not event:
        return None
    return DashboardEventRef(
        id=str(event.id),
        name=event.name,
        start_date=event.start_date,
        end_date=event.end_date,
        event_status=event.effective_event_status,
    )


def _safe_ref(doc, field: str):
    """Dereference a ReferenceField, or None if the target document is gone."""
    try:
        return getattr(doc, field, None)
    except (DoesNotExist, FieldDoesNotExist):
        return None


def _racer_display_name(racer) -> str:
    if not racer:
        return "—"
    first = getattr(racer, "first_name", "") or ""
    last = getattr(racer, "last_name", "") or ""
    full = f"{first} {last}".strip()
    return full or getattr(racer, "email", None) or "—"


class DashboardController:
    @staticmethod
    def build_summary(
        *,
        scope: ScopePreset = "auto",
        event_id: str | None = None,
    ) -> DashboardSummaryResponse:
        now = utcnow()
        config_doc = HydroDragsConfig.get()
        pricing = PricingConfig(
            ihra_membership_price=float(config_doc.ihra_membership_price or 0),
            spectator_single_day_price=float(
                config_doc.spectator_single_day_price or 0
            ),
            spectator_weekend_price=float(config_doc.spectator_weekend_price or 0),
        )

        all_events = list(Event.objects.order_by("start_date"))
        snapshots = [_event_snapshot(e) for e in all_events]
        event_by_id = {str(e.id): e for e in all_events}

        explicit_name = None
        if event_id and event_id in event_by_id:
            explicit_name = event_by_id[event_id].name

        resolved = resolve_scope(
            scope=scope,
            event_id=event_id,
            events=snapshots,
            now=now,
            explicit_event_name=explicit_name,
        )

        reg_qs = EventRegistration.objects(**resolved.registration_filters())
        checkout_qs = PayPalCheckout.objects(**resolved.checkout_filters())
        ticket_qs = SpectatorTicket.objects(**resolved.ticket_filters())

        registrations = list(reg_qs.select_related())
        checkouts = list(checkout_qs.select_related())
        tickets = list(ticket_qs.select_related())

        reg_rows = [
            {
                "class_key": r.class_key,
                "class_name": r.class_name,
                "racer": str(r.racer.id) if r.racer else None,
                "created_at": r.created_at,
            }
            for r in registrations
        ]

        unique_racers = len({row["racer"] for row in reg_rows if row["racer"]})
        total_entries = len(registrations)
        by_class_raw = registrations_by_class_from_rows(reg_rows)
        over_time_raw = registrations_over_time_from_rows(reg_rows)

        revenue_totals = aggregate_revenue(
            checkouts,
            pricing,
            event_by_id=event_by_id,
            refunds=0.0,
        )

        pass_stats = pass_counts_from_tickets(tickets)
        status_rows = payment_status_breakdown(checkouts)

        current_ev_doc = None
        next_ev_doc = None
        if resolved.event_id and resolved.event_id in event_by_id:
            ev = event_by_id[resolved.event_id]
            if resolved.preset == "current_event":
                current_ev_doc = ev
        else:
            current_snap = pick_current_event(snapshots, now)
            next_snap = pick_next_event(snapshots, now)
            if current_snap:
                current_ev_doc = event_by_id.get(current_snap.id)
            if next_snap:
                next_ev_doc = event_by_id.get(next_snap.id)

        next_for_countdown = next_ev_doc
        if not next_for_countdown:
            next_snap = pick_next_event(snapshots, now)
            if next_snap:
                next_for_countdown = event_by_id.get(next_snap.id)

        days_until = days_until_event(
            _event_snapshot(next_for_countdown) if next_for_countdown else None,
            now,
        )

        class_fill = [
            ClassFillItem(
                class_key=item["class_key"],
                class_name=item["class_name"],
                entries=item["count"],
            )
            for item in by_class_raw
        ]

        recent_regs = sorted(
            registrations,
            key=lambda r: r.created_at or now,
            reverse=True,
        )[:10]

        recent_payments_sorted = sorted(
            checkouts,
            key=lambda c: c.captured_at or c.created_at or now,
            reverse=True,
        )[:10]

        avg_per_racer = avg_revenue_per_racer(
            revenue_totals.breakdown.event,
            unique_racers,
        )

        ticket_cats = count_tickets_by_category(tickets)
        per_event = registrations_per_event_from_rows(registrations)
        rv_chart = racer_vs_attendee_chart(
            racer_entries=total_entries,
            ticket_counts=ticket_cats,
        )

        shirt_qs = ShirtOrder.objects(**resolved.registration_filters())
        if resolved.event_id:
            shirt_qs = ShirtOrder.objects(event=resolved.event_id)
        shirt_summary = summarize_shirt_orders(list(shirt_qs))

        pricing_warning = None
        if pricing.spectator_single_day_price <= 0:
            pricing_warning = (
                "Spectator day pass price is $0 in config — day pass revenue may show as $0."
            )

        total_attendees = (
            unique_racers
            + ticket_cats.get("spectator", 0)
            + ticket_cats.get("vendor", 0)
            + ticket_cats.get("sponsor", 0)
            + ticket_cats.get("vip", 0)
        )

        return DashboardSummaryResponse(
            generated_at=now,
            scope=DashboardScopeMeta(
                preset=resolved.preset,
                label=resolved.label,
                event_id=resolved.event_id,
                event_name=resolved.event_name,
                date_from=resolved.date_from,
                date_to=resolved.date_to,
            ),
            event_overview=DashboardEventOverview(
                total_events=count_events_in_scope(snapshots, resolved),
                upcoming_events=count_upcoming_events(snapshots, now, resolved),
                current_event=_event_ref(current_ev_doc),
                next_event=_event_ref(next_for_countdown or next_ev_doc),
                days_until_next_event=days_until,
            ),
            attendees=DashboardAttendeeCounts(
                unique_racers=unique_racers,
                racer_registration_entries=total_entries,
                spectators=ticket_cats.get("spectator", 0),
                vendors=ticket_cats.get("vendor", 0),
                sponsors=ticket_cats.get("sponsor", 0),
                vip=ticket_cats.get("vip", 0),
                total_attendees=total_attendees,
            ),
            registrations=DashboardRegistrations(
                unique_racers=unique_racers,
                total_entries=total_entries,
                classes_with_registrations=len(by_class_raw),
                by_class=[
                    ClassCountItem(
                        class_key=x["class_key"],
                        class_name=x["class_name"],
                        count=x["count"],
                    )
                    for x in by_class_raw
                ],
                over_time=[
                    PeriodCountItem(period=x["period"], count=x["count"])
                    for x in over_time_raw
                ],
                class_fill=class_fill,
                per_event=[
                    EventRegistrationCountItem(
                        event_id=x["event_id"],
                        event_name=x["event_name"],
                        count=x["count"],
                    )
                    for x in per_event
                ],
                racer_vs_attendee=[
                    CategoryCountItem(category=x["category"], count=x["count"])
                    for x in rv_chart
                ],
            ),
            revenue=DashboardRevenue(
                gross=revenue_totals.gross,
                net=revenue_totals.net,
                refunds=revenue_totals.refunds,
                pending=revenue_totals.pending,
                discounts_given=revenue_totals.discounts_given,
                event=revenue_totals.breakdown.event,
                spectator=revenue_totals.breakdown.spectator,
                membership=revenue_totals.breakdown.membership,
                day_pass_revenue=revenue_totals.day_pass_revenue,
                weekend_pass_revenue=revenue_totals.weekend_pass_revenue,
                by_source=[
                    RevenueBySourceItem(source="event", amount=revenue_totals.breakdown.event),
                    RevenueBySourceItem(
                        source="spectator", amount=revenue_totals.breakdown.spectator
                    ),
                    RevenueBySourceItem(
                        source="membership", amount=revenue_totals.breakdown.membership
                    ),
                    RevenueBySourceItem(
                        source="day_pass", amount=revenue_totals.day_pass_revenue
                    ),
                    RevenueBySourceItem(
                        source="weekend_pass", amount=revenue_totals.weekend_pass_revenue
                    ),
                ],
                avg_revenue_per_racer=avg_per_racer,
                pricing_config_warning=pricing_warning,
            ),
            shirts=DashboardShirts(
                total_orders=shirt_summary["total_orders"],
                total_quantity=shirt_summary["total_quantity"],
                by_size=shirt_summary["by_size"],
            ),
            spectators=DashboardSpectators(
                day_passes_issued=pass_stats["day_passes_issued"],
                weekend_passes_issued=pass_stats["weekend_passes_issued"],
                day_passes_paid=pass_stats["day_passes_paid"],
                weekend_passes_paid=pass_stats["weekend_passes_paid"],
            ),
            payments=DashboardPayments(
                captured_count=revenue_totals.captured_count,
                pending_count=revenue_totals.pending_count,
                status_breakdown=[
                    PaymentStatusItem(status=x["status"], count=x["count"])
                    for x in status_rows
                ],
            ),
            recent_registrations=[
                DashboardRecentRegistration(
                    id=str(r.id),
                    created_at=r.created_at,
                    racer_name=_racer_display_name(_safe_ref(r, "racer")),
                    class_name=r.class_name,
                    event_name=(event.name if (event := _safe_ref(r, "event")) else "—"),
                    is_paid=bool(r.is_paid),
                    payment_status=resolve_registration_payment_info(
                        r, config=pricing, event=event
                    ).payment_status,
                    payment_status_label=resolve_registration_payment_info(
                        r, config=pricing, event=event
                    ).payment_status_label,
                    amount_collected=resolve_registration_payment_info(
                        r, config=pricing, event=event
                    ).amount_collected,
                )
                for r in recent_regs
            ],
            recent_payments=[
                DashboardRecentPayment(
                    id=str(c.id),
                    paypal_order_id=c.paypal_order_id,
                    created_at=c.created_at,
                    captured_at=c.captured_at,
                    total_amount=float(c.total_amount or 0),
                    is_captured=bool(c.is_captured),
                    event_name=(
                        event.name if (event := _safe_ref(c, "event")) else None
                    ),
                    racer_name=(
                        _racer_display_name(racer)
                        if (racer := _safe_ref(c, "racer"))
                        else None
                    ),
                    purchaser_name=getattr(c, "purchaser_name", None),
                )
                for c in recent_payments_sorted
            ],
        )
