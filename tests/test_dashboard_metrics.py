"""Unit tests for dashboard metric helpers (no database)."""

from datetime import datetime, timezone
from types import SimpleNamespace

import pytest

from core.services.dashboard_metrics import (
    EventSnapshot,
    PricingConfig,
    aggregate_revenue,
    count_tickets_by_category,
    count_unique_racers_from_ids,
    days_until_event,
    decompose_checkout_revenue,
    payment_status_breakdown,
    pick_current_event,
    pick_next_event,
    pick_upcoming_events,
    registrations_by_class_from_rows,
    resolve_scope,
    season_bounds,
)


UTC = timezone.utc
CONFIG = PricingConfig(
    ihra_membership_price=85.0,
    spectator_single_day_price=30.0,
    spectator_weekend_price=40.0,
)


def _checkout(**kwargs):
    defaults = {
        "class_entries": {},
        "discount_applied": 0.0,
        "purchase_ihra_membership": False,
        "spectator_single_day_passes": 0,
        "spectator_weekend_passes": 0,
        "total_amount": 0.0,
        "is_captured": True,
        "event": None,
    }
    defaults.update(kwargs)
    return SimpleNamespace(**defaults)


class TestDecomposeCheckoutRevenue:
    def test_promo_all_classes_event_revenue_not_double_list_price(self):
        prices = {"pro_stock": 250.0, "pro_spec": 250.0}
        part = decompose_checkout_revenue(
            class_entries={"pro_stock": "pwc1", "pro_spec": "pwc2"},
            discount_applied=500.0,
            purchase_ihra_membership=False,
            spectator_single_day_passes=0,
            spectator_weekend_passes=0,
            class_prices=prices,
            config=CONFIG,
        )
        assert part.event == 0.0

    def test_single_class_promo(self):
        prices = {"pro_stock": 250.0, "pro_spec": 250.0}
        part = decompose_checkout_revenue(
            class_entries={"pro_stock": "pwc1", "pro_spec": "pwc2"},
            discount_applied=250.0,
            purchase_ihra_membership=False,
            spectator_single_day_passes=0,
            spectator_weekend_passes=0,
            class_prices=prices,
            config=CONFIG,
        )
        assert part.event == 250.0

    def test_mixed_checkout(self):
        prices = {"pro_stock": 150.0}
        part = decompose_checkout_revenue(
            class_entries={"pro_stock": "pwc1"},
            discount_applied=0.0,
            purchase_ihra_membership=True,
            spectator_single_day_passes=2,
            spectator_weekend_passes=1,
            class_prices=prices,
            config=CONFIG,
        )
        assert part.event == 150.0
        assert part.membership == 85.0
        assert part.spectator == 100.0  # 2*30 + 1*40

    def test_ihra_membership_promo_does_not_reduce_class_revenue(self):
        prices = {"pro_stock": 150.0}
        part = decompose_checkout_revenue(
            class_entries={"pro_stock": "pwc1"},
            discount_applied=0.0,
            purchase_ihra_membership=True,
            spectator_single_day_passes=0,
            spectator_weekend_passes=0,
            class_prices=prices,
            config=CONFIG,
            membership_discount=85.0,
        )
        assert part.event == 150.0
        assert part.membership == 0.0

    def test_spectator_only(self):
        part = decompose_checkout_revenue(
            class_entries={},
            discount_applied=0.0,
            purchase_ihra_membership=False,
            spectator_single_day_passes=1,
            spectator_weekend_passes=0,
            class_prices={},
            config=CONFIG,
        )
        assert part.event == 0.0
        assert part.spectator == 30.0

    def test_uncaptured_returns_zero(self):
        part = decompose_checkout_revenue(
            class_entries={"pro_stock": "pwc1"},
            discount_applied=0.0,
            purchase_ihra_membership=False,
            spectator_single_day_passes=0,
            spectator_weekend_passes=0,
            class_prices={"pro_stock": 150.0},
            config=CONFIG,
            is_captured=False,
        )
        assert part.event == 0.0
        assert part.spectator == 0.0

    def test_free_captured_checkout(self):
        part = decompose_checkout_revenue(
            class_entries={"pro_stock": "pwc1"},
            discount_applied=150.0,
            purchase_ihra_membership=False,
            spectator_single_day_passes=0,
            spectator_weekend_passes=0,
            class_prices={"pro_stock": 150.0},
            config=CONFIG,
        )
        assert part.event == 0.0


class TestAggregateRevenue:
    def test_discounts_and_pass_revenue_split(self):
        config = PricingConfig(
            spectator_single_day_price=30.0,
            spectator_weekend_price=40.0,
        )
        checkouts = [
            _checkout(
                total_amount=100.0,
                is_captured=True,
                discount_applied=10.0,
                spectator_single_day_passes=1,
                spectator_weekend_passes=1,
            ),
        ]
        totals = aggregate_revenue(checkouts, config)
        assert totals.discounts_given == 10.0
        assert totals.day_pass_revenue == 30.0
        assert totals.weekend_pass_revenue == 40.0

    def test_gross_excludes_uncaptured_from_pending(self):
        checkouts = [
            _checkout(total_amount=250.0, is_captured=True),
            _checkout(total_amount=100.0, is_captured=False),
        ]
        totals = aggregate_revenue(checkouts, CONFIG)
        assert totals.gross == 250.0
        assert totals.pending == 0.0
        assert totals.pending_count == 0
        assert totals.captured_count == 1
        assert totals.net == 250.0
        assert totals.refunds == 0.0

    def test_payment_status_incomplete_not_pending(self):
        checkouts = [
            _checkout(total_amount=50.0, is_captured=False),
            _checkout(total_amount=0.0, is_captured=False),
        ]
        rows = payment_status_breakdown(checkouts)
        by_status = {r["status"]: r["count"] for r in rows}
        assert by_status.get("incomplete") == 1
        assert by_status.get("abandoned") == 1
        assert "pending" not in by_status

    def test_net_minus_refunds(self):
        checkouts = [_checkout(total_amount=200.0, is_captured=True)]
        totals = aggregate_revenue(checkouts, CONFIG, refunds=50.0)
        assert totals.net == 150.0


class TestRegistrationCounts:
    def test_unique_racers_vs_entries(self):
        racer_a = "racer-a"
        racer_b = "racer-b"
        rows = [
            {"class_key": "c1", "class_name": "Class 1", "racer": racer_a},
            {"class_key": "c2", "class_name": "Class 2", "racer": racer_a},
            {"class_key": "c1", "class_name": "Class 1", "racer": racer_b},
        ]
        assert count_unique_racers_from_ids([r["racer"] for r in rows]) == 2
        assert len(rows) == 3
        by_class = registrations_by_class_from_rows(rows)
        assert sum(x["count"] for x in by_class) == 3
        c1 = next(x for x in by_class if x["class_key"] == "c1")
        assert c1["count"] == 2


class TestEventPicking:
    def test_no_upcoming_events(self):
        now = datetime(2026, 6, 1, tzinfo=UTC)
        events = [
            EventSnapshot(
                id="1",
                name="Past",
                start_date=datetime(2026, 1, 1, tzinfo=UTC),
                end_date=datetime(2026, 1, 2, tzinfo=UTC),
            ),
        ]
        assert pick_next_event(events, now) is None
        assert pick_upcoming_events(events, now) == []

    def test_pick_upcoming_events_includes_all_future(self):
        now = datetime(2026, 5, 1, tzinfo=UTC)
        events = [
            EventSnapshot(
                id="1",
                name="Past",
                start_date=datetime(2026, 1, 1, tzinfo=UTC),
                end_date=datetime(2026, 1, 2, tzinfo=UTC),
            ),
            EventSnapshot(
                id="2",
                name="Summer",
                start_date=datetime(2026, 6, 15, tzinfo=UTC),
            ),
            EventSnapshot(
                id="3",
                name="Fall",
                start_date=datetime(2026, 9, 1, tzinfo=UTC),
            ),
        ]
        upcoming = pick_upcoming_events(events, now)
        assert [e.id for e in upcoming] == ["2", "3"]
        assert pick_next_event(events, now).id == "2"

    def test_countdown_next_event(self):
        now = datetime(2026, 5, 1, tzinfo=UTC)
        nxt = EventSnapshot(
            id="2",
            name="Summer",
            start_date=datetime(2026, 6, 15, tzinfo=UTC),
        )
        assert days_until_event(nxt, now) == 45

    def test_current_event(self):
        now = datetime(2026, 6, 10, tzinfo=UTC)
        events = [
            EventSnapshot(
                id="1",
                name="Live",
                start_date=datetime(2026, 6, 1, tzinfo=UTC),
                end_date=datetime(2026, 6, 20, tzinfo=UTC),
            ),
        ]
        assert pick_current_event(events, now) is not None
        assert pick_current_event(events, now).name == "Live"


class TestTicketCategories:
    def test_count_by_category(self):
        tickets = [
            SimpleNamespace(attendee_category="spectator"),
            SimpleNamespace(attendee_category="vendor"),
            SimpleNamespace(attendee_category=None),
        ]
        counts = count_tickets_by_category(tickets)
        assert counts["spectator"] == 2
        assert counts["vendor"] == 1


class TestScope:
    def test_auto_falls_back_to_all(self):
        now = datetime(2026, 1, 1, tzinfo=UTC)
        scope = resolve_scope(scope="auto", event_id=None, events=[], now=now)
        assert scope.preset == "all"

    def test_auto_with_current_event_aggregates_all_events(self):
        """Auto no longer scopes to the live event; operators use current_event for that."""
        now = datetime(2026, 6, 10, tzinfo=UTC)
        events = [
            EventSnapshot(
                id="1",
                name="Live",
                start_date=datetime(2026, 6, 1, tzinfo=UTC),
                end_date=datetime(2026, 6, 20, tzinfo=UTC),
            ),
        ]
        scope = resolve_scope(scope="auto", event_id=None, events=events, now=now)
        assert scope.preset == "all"
        assert scope.event_id is None
        assert scope.label == "All time — all events"

    def test_season_bounds(self):
        now = datetime(2026, 7, 4, tzinfo=UTC)
        start, end = season_bounds(now)
        assert start.year == 2026 and start.month == 1
        assert end.year == 2026 and end.month == 12

    def test_last_30_days_has_date_from(self):
        now = datetime(2026, 5, 22, tzinfo=UTC)
        scope = resolve_scope(
            scope="last_30_days",
            event_id=None,
            events=[],
            now=now,
        )
        assert scope.date_from is not None
        assert scope.date_to == now

    def test_upcoming_events_scope_includes_all_future(self):
        now = datetime(2026, 5, 1, tzinfo=UTC)
        events = [
            EventSnapshot(
                id="1",
                name="Past",
                start_date=datetime(2026, 1, 1, tzinfo=UTC),
                end_date=datetime(2026, 1, 2, tzinfo=UTC),
            ),
            EventSnapshot(
                id="2",
                name="Summer",
                start_date=datetime(2026, 6, 15, tzinfo=UTC),
            ),
            EventSnapshot(
                id="3",
                name="Fall",
                start_date=datetime(2026, 9, 1, tzinfo=UTC),
            ),
        ]
        scope = resolve_scope(
            scope="upcoming_events",
            event_id=None,
            events=events,
            now=now,
        )
        assert scope.preset == "upcoming_events"
        assert scope.event_ids == ["2", "3"]
        assert scope.event_id is None
        assert scope.label == "Upcoming events (2)"
        assert scope.registration_filters() == {"event__in": ["2", "3"]}
