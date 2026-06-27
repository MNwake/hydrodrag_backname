"""Regression tests for event lifecycle, history snapshots, and mobile listing behavior."""

from __future__ import annotations

from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from core.controllers.event_controller import EventController
from core.models.event import EventStatus, resolve_event_status
from core.services.event_results import (
    _bracket_rank_key,
    rebuild_event_results_if_missing,
)
from server.base_models.event import EventBase, EventStatus as ApiEventStatus
from server.routes.admin.events import router as admin_events_router
from server.routes.admin.matchups import router as admin_matchups_router
from server.routes.admin.registrations import router as admin_registrations_router
from server.routes.admin.speed import router as admin_speed_router
from server.routes.event import router as public_events_router
from server.routes.racer import router as racer_router
from utils.dependencies import require_admin_key

UTC = timezone.utc
FIXED_NOW = datetime(2026, 3, 1, 12, 0, tzinfo=UTC)


def _completed_event(**overrides):
    event = MagicMock()
    event.id = overrides.pop("id", "evt-completed")
    event.event_status = EventStatus.COMPLETED.value
    event.completed_at = overrides.pop("completed_at", FIXED_NOW)
    event.published_at = overrides.pop("published_at", datetime(2026, 1, 1, tzinfo=UTC))
    event.name = overrides.pop("name", "Winter Nationals")
    event.format = overrides.pop("format", "double_elimination")
    event.updated_at = FIXED_NOW
    event.save = MagicMock()
    for key, value in overrides.items():
        setattr(event, key, value)
    return event


def _make_admin_client(*routers) -> TestClient:
    app = FastAPI()
    for router, prefix in routers:
        app.include_router(router, prefix=prefix)
    app.dependency_overrides[require_admin_key] = lambda: None
    return TestClient(app)


def _event_mongo_dict(**overrides):
    base = {
        "_id": "evt-1",
        "created_at": FIXED_NOW,
        "updated_at": FIXED_NOW,
        "name": "Sample Event",
        "start_date": FIXED_NOW,
        "is_published": True,
        "location": {"name": "Track"},
        "event_info": {},
        "schedule": [],
        "classes": [],
        "rules": [],
    }
    base.update(overrides)
    return base


def _mock_event_results_query(results):
    query = MagicMock()
    related = MagicMock()
    related.order_by.return_value = results
    related.__iter__ = MagicMock(return_value=iter(results))
    query.select_related.return_value = related
    query.order_by.return_value = results
    return query


# ------------------------------------------------------------------
# Legacy DB compatibility
# ------------------------------------------------------------------


class TestLegacyEventStatusCompatibility:
    def test_resolve_event_status_from_legacy_only(self):
        assert resolve_event_status(None, "open") == EventStatus.POSTED.value
        assert resolve_event_status("", "past") == EventStatus.COMPLETED.value

    def test_resolve_event_status_prefers_explicit_lifecycle(self):
        assert resolve_event_status("completed", "open") == EventStatus.COMPLETED.value

    def test_resolve_event_status_upgrades_draft_when_legacy_posted(self):
        assert resolve_event_status("draft", "open") == EventStatus.POSTED.value


# ------------------------------------------------------------------
# 1. Repeated mark-complete calls
# ------------------------------------------------------------------


class TestMarkCompleteIdempotency:
    @pytest.mark.asyncio
    @patch("core.controllers.event_controller.rebuild_event_results_if_missing")
    @patch("core.controllers.event_controller.rebuild_event_results")
    @patch("core.controllers.event_controller.utcnow", return_value=FIXED_NOW)
    async def test_first_call_creates_snapshots(
        self, _mock_now, mock_rebuild, mock_rebuild_if_missing
    ):
        event = MagicMock()
        event.event_status = EventStatus.POSTED.value
        event.completed_at = None
        event.save = MagicMock()

        updated = await EventController(event).mark_event_complete()

        assert updated.event_status == EventStatus.COMPLETED.value
        assert updated.completed_at == FIXED_NOW
        event.save.assert_called_once()
        mock_rebuild.assert_called_once_with(event)
        mock_rebuild_if_missing.assert_not_called()

    @pytest.mark.asyncio
    @patch("core.controllers.event_controller.rebuild_event_results_if_missing", return_value=False)
    @patch("core.controllers.event_controller.rebuild_event_results")
    async def test_second_call_is_noop_when_snapshots_exist(
        self, mock_rebuild, mock_rebuild_if_missing
    ):
        completed_at = datetime(2026, 2, 15, 8, 0, tzinfo=UTC)
        event = _completed_event(completed_at=completed_at)

        updated = await EventController(event).mark_event_complete()

        assert updated.completed_at == completed_at
        mock_rebuild_if_missing.assert_called_once_with(event)
        mock_rebuild.assert_not_called()
        event.save.assert_not_called()


# ------------------------------------------------------------------
# 2. Completed event mutation guards (409)
# ------------------------------------------------------------------


class TestCompletedEventMutationGuards:
    def setup_method(self):
        self.event = _completed_event()
        self.client = _make_admin_client(
            (admin_events_router, "/admin"),
            (admin_matchups_router, "/admin"),
            (admin_registrations_router, "/admin"),
            (admin_speed_router, "/admin"),
        )

    @patch("server.routes.admin.events.Event")
    def test_event_update_returns_409(self, mock_event_cls):
        mock_event_cls.objects.return_value.first.return_value = self.event
        res = self.client.patch(
            "/admin/events/evt-completed",
            json={"name": "Renamed"},
            headers={"X-Admin-Key": "test"},
        )
        assert res.status_code == 409
        assert "read-only" in res.json()["detail"].lower()

    @patch("server.routes.admin.registrations.EventRegistration")
    def test_registration_patch_returns_409(self, mock_reg_cls):
        reg = MagicMock()
        reg.event = self.event
        mock_reg_cls.objects.return_value.first.return_value = reg
        res = self.client.patch(
            "/admin/registrations/reg-1",
            json={"losses": 1},
            headers={"X-Admin-Key": "test"},
        )
        assert res.status_code == 409

    @patch("server.routes.admin.matchups.Event")
    def test_matchup_winner_returns_409(self, mock_event_cls):
        mock_event_cls.objects.return_value.first.return_value = self.event
        res = self.client.post(
            "/admin/events/evt-completed/matchups/rounds/r1/matchups/m1/winner",
            json={"winner": "reg-1"},
            headers={"X-Admin-Key": "test"},
        )
        assert res.status_code == 409

    @patch("server.routes.admin.speed.get_event")
    def test_speed_update_returns_409(self, mock_get_event):
        mock_get_event.return_value = self.event
        res = self.client.post(
            "/admin/speed/update",
            json={
                "event_id": "evt-completed",
                "class_key": "pro_stock",
                "registration_id": "reg-1",
                "speed": 72.5,
            },
            headers={"X-Admin-Key": "test"},
        )
        assert res.status_code == 409


# ------------------------------------------------------------------
# 3. Duplicate event behavior
# ------------------------------------------------------------------


class TestDuplicateEventBehavior:
    def test_copy_config_excludes_runtime_fields(self):
        source = MagicMock()
        source.to_mongo.return_value.to_dict.return_value = {
            "_id": "source-id",
            "created_at": FIXED_NOW,
            "updated_at": FIXED_NOW,
            "name": "Source Event",
            "event_status": EventStatus.COMPLETED.value,
            "is_published": True,
            "published_at": FIXED_NOW,
            "completed_at": FIXED_NOW,
            "results_url": "https://example.com/results",
            "results": {"winner": "racer-1"},
            "image_updated_at": FIXED_NOW,
            "schedule": [{"id": "sched-1", "day": "Saturday", "description": "Racing"}],
        }

        data = EventController._copy_config_data(source)

        assert data["event_status"] == EventStatus.DRAFT.value
        assert data["is_published"] is False
        assert data["published_at"] is None
        assert data["completed_at"] is None
        assert "results" not in data
        assert "results_url" not in data
        assert "_id" not in data
        assert data["schedule"][0]["id"] == "sched-1"

    @pytest.mark.asyncio
    @patch("core.controllers.event_controller.uuid4")
    @patch("core.controllers.event_controller.Event")
    async def test_duplicate_regenerates_schedule_ids(self, mock_event_cls, mock_uuid4):
        mock_uuid4.return_value.hex = "new-schedule-id"
        source = MagicMock()
        source.to_mongo.return_value.to_dict.return_value = {
            "_id": "source-id",
            "created_at": FIXED_NOW,
            "updated_at": FIXED_NOW,
            "name": "Source Event",
            "event_status": EventStatus.COMPLETED.value,
            "is_published": True,
            "schedule": [{"id": "sched-1", "day": "Saturday", "description": "Racing"}],
        }
        created = MagicMock()
        mock_event_cls.return_value = created

        await EventController.duplicate_event(
            source,
            new_name="Copy Event",
            start_date=datetime(2026, 6, 1, tzinfo=UTC),
        )

        kwargs = mock_event_cls.call_args.kwargs
        assert kwargs["schedule"][0]["id"] == "new-schedule-id"

    @pytest.mark.asyncio
    @patch("core.controllers.event_controller.Event")
    async def test_duplicate_event_creates_independent_draft(self, mock_event_cls):
        source = MagicMock()
        source.to_mongo.return_value.to_dict.return_value = {
            "_id": "source-id",
            "created_at": FIXED_NOW,
            "updated_at": FIXED_NOW,
            "name": "Source Event",
            "event_status": EventStatus.COMPLETED.value,
            "is_published": True,
            "published_at": FIXED_NOW,
            "completed_at": FIXED_NOW,
            "results": {"any": "data"},
            "schedule": [],
        }
        created = MagicMock()
        created.event_status = EventStatus.DRAFT.value
        created.published_at = None
        created.completed_at = None
        mock_event_cls.return_value = created

        result = await EventController.duplicate_event(
            source,
            new_name="Copy Event",
            start_date=datetime(2026, 6, 1, tzinfo=UTC),
        )

        assert result is created
        mock_event_cls.assert_called_once()
        kwargs = mock_event_cls.call_args.kwargs
        assert kwargs["event_status"] == EventStatus.DRAFT.value
        assert kwargs["published_at"] is None
        assert kwargs["completed_at"] is None
        assert "results" not in kwargs
        created.save.assert_called_once()


# ------------------------------------------------------------------
# 4. Backfill script behavior
# ------------------------------------------------------------------


class TestBracketResultsRanking:
    def test_tied_record_ranks_later_elimination_higher(self):
        earlier = datetime(2026, 5, 23, 20, 5, 45, tzinfo=UTC)
        later = datetime(2026, 5, 23, 20, 5, 53, tzinfo=UTC)

        sr = MagicMock()
        sr.id = "reg-sr"
        sr.losses = 2
        sr.eliminated_at = earlier
        sr.created_at = earlier

        jr = MagicMock()
        jr.id = "reg-jr"
        jr.losses = 2
        jr.eliminated_at = later
        jr.created_at = later

        win_counts = {"reg-sr": 3, "reg-jr": 3}
        loss_counts = {"reg-sr": 2, "reg-jr": 2}
        last_loss_round = {"reg-sr": 4, "reg-jr": 5}

        ranked = sorted(
            [sr, jr],
            key=lambda reg: _bracket_rank_key(
                reg,
                win_counts=win_counts,
                loss_counts=loss_counts,
                last_loss_round=last_loss_round,
            ),
        )

        assert [str(r.id) for r in ranked] == ["reg-jr", "reg-sr"]


class TestEventResultsBackfill:
    @patch("core.services.event_results.rebuild_event_results")
    @patch("core.services.event_results.EventResult")
    def test_if_missing_creates_snapshots(self, mock_result_cls, mock_rebuild):
        event = MagicMock()
        mock_result_cls.objects.return_value.first.return_value = None
        mock_rebuild.return_value = 2

        created = rebuild_event_results_if_missing(event)

        assert created is True
        mock_rebuild.assert_called_once_with(event)

    @patch("core.services.event_results.rebuild_event_results")
    @patch("core.services.event_results.EventResult")
    def test_if_present_does_not_rebuild(self, mock_result_cls, mock_rebuild):
        event = MagicMock()
        mock_result_cls.objects.return_value.first.return_value = MagicMock()

        created = rebuild_event_results_if_missing(event)

        assert created is False
        mock_rebuild.assert_not_called()

    @patch("scripts.rebuild_event_results.rebuild_event_results_if_missing")
    @patch("scripts.rebuild_event_results.rebuild_event_results")
    @patch("scripts.rebuild_event_results.EventResult")
    @patch("scripts.rebuild_event_results.Event")
    @patch("scripts.rebuild_event_results.disconnect")
    @patch("scripts.rebuild_event_results.connect")
    def test_backfill_script_default_skips_existing(
        self,
        _connect,
        _disconnect,
        mock_event_cls,
        mock_result_cls,
        mock_force_rebuild,
        mock_if_missing,
    ):
        from scripts import rebuild_event_results as script

        event_missing = MagicMock(id="evt-missing", name="Missing")
        event_existing = MagicMock(id="evt-existing", name="Existing")
        mock_event_cls.objects.return_value = [event_missing, event_existing]
        mock_if_missing.side_effect = [True, False]
        mock_result_cls.objects.return_value.count.return_value = 3

        with patch.object(script, "connect", _connect), patch.object(
            script, "disconnect", _disconnect
        ), patch.object(script.argparse.ArgumentParser, "parse_args") as mock_parse:
            mock_parse.return_value = SimpleNamespace(
                database_url="mongodb://localhost/test",
                force=False,
            )
            exit_code = script.main()

        assert exit_code == 0
        mock_if_missing.assert_any_call(event_missing)
        mock_if_missing.assert_any_call(event_existing)
        mock_force_rebuild.assert_not_called()

    @patch("scripts.rebuild_event_results.rebuild_event_results")
    @patch("scripts.rebuild_event_results.Event")
    @patch("scripts.rebuild_event_results.disconnect")
    @patch("scripts.rebuild_event_results.connect")
    def test_backfill_script_force_rebuilds(
        self, _connect, _disconnect, mock_event_cls, mock_rebuild
    ):
        from scripts import rebuild_event_results as script

        event = MagicMock(id="evt-1", name="Force Me")
        mock_event_cls.objects.return_value = [event]
        mock_rebuild.return_value = 4

        with patch.object(script, "connect", _connect), patch.object(
            script, "disconnect", _disconnect
        ), patch.object(script.argparse.ArgumentParser, "parse_args") as mock_parse:
            mock_parse.return_value = SimpleNamespace(
                database_url="mongodb://localhost/test",
                force=True,
            )
            exit_code = script.main()

        assert exit_code == 0
        mock_rebuild.assert_called_once_with(event)


# ------------------------------------------------------------------
# 5. Mobile event lifecycle behavior
# ------------------------------------------------------------------


class TestMobileEventLifecycle:
    def setup_method(self):
        app = FastAPI()
        app.include_router(public_events_router)
        self.client = TestClient(app)

    @staticmethod
    def _chainable_query(events):
        query = MagicMock()
        query.filter.return_value = query
        query.order_by.return_value = query
        query.skip.return_value = query
        query.limit.return_value = iter(events)
        query.count.return_value = len(events)
        return query

    @patch("server.routes.event.Event")
    def test_draft_events_hidden_from_upcoming(self, mock_event_cls):
        query = self._chainable_query([])
        mock_event_cls.objects = query

        res = self.client.get("/events/?published_only=true&lifecycle=posted")

        assert res.status_code == 200
        assert res.json()["events"] == []
        query.filter.assert_any_call(is_published=True)
        query.filter.assert_any_call(event_status="posted")

    @patch("server.routes.event.Event")
    def test_posted_events_appear_in_upcoming(self, mock_event_cls):
        posted = MagicMock()
        posted.to_mongo.return_value.to_dict.return_value = _event_mongo_dict(
            _id="evt-posted", event_status="posted"
        )
        mock_event_cls.objects = self._chainable_query([posted])

        res = self.client.get("/events/?published_only=true&lifecycle=posted")

        assert res.status_code == 200
        assert len(res.json()["events"]) == 1
        assert res.json()["events"][0]["event_status"] == "posted"

    @patch("server.routes.event.Event")
    def test_completed_events_appear_in_past(self, mock_event_cls):
        completed = MagicMock()
        completed.to_mongo.return_value.to_dict.return_value = _event_mongo_dict(
            _id="evt-past", event_status="completed"
        )
        mock_event_cls.objects.filter.return_value = self._chainable_query([completed])

        res = self.client.get("/events/past")

        assert res.status_code == 200
        assert len(res.json()["events"]) == 1
        mock_event_cls.objects.filter.assert_called_once_with(
            event_status=EventStatus.COMPLETED.value,
            is_published=True,
        )

    @pytest.mark.parametrize(
        ("legacy", "expected"),
        [
            ("upcoming", ApiEventStatus.POSTED),
            ("open", ApiEventStatus.POSTED),
            ("closed", ApiEventStatus.POSTED),
            ("past", ApiEventStatus.COMPLETED),
        ],
    )
    def test_legacy_registration_status_maps_to_event_status(self, legacy, expected):
        payload = _event_mongo_dict(registration_status=legacy)
        payload.pop("event_status", None)
        payload["id"] = payload.pop("_id")
        event = EventBase.model_validate(payload)
        assert event.event_status == expected

    def test_legacy_registration_status_overrides_default_draft(self):
        payload = _event_mongo_dict(registration_status="open", event_status="draft")
        payload["id"] = payload.pop("_id")
        event = EventBase.model_validate(payload)
        assert event.event_status == ApiEventStatus.POSTED

    def test_event_model_accepts_legacy_registration_status_field(self):
        from core.models.event import Event

        assert "registration_status" in Event._fields

    @patch("server.routes.event.rebuild_event_results")
    @patch("server.routes.event.EventResult")
    @patch("server.routes.event.Event")
    def test_completed_event_results_endpoint(
        self, mock_event_cls, mock_result_cls, _mock_rebuild
    ):
        event = _completed_event(id="evt-results")
        mock_event_cls.objects.return_value.first.return_value = event

        racer = MagicMock()
        racer.id = "racer-1"
        racer.first_name = "Alex"
        racer.last_name = "Rider"
        racer.profile_image_path = None

        row = MagicMock()
        row.racer = racer
        row.class_key = "pro_stock"
        row.class_name = "Pro Stock"
        row.pwc_identifier = "42"
        row.placement = 1
        row.wins = 3
        row.losses = 1
        row.rounds_completed = 4

        results_qs = MagicMock()
        results_qs.order_by.return_value = [row]
        mock_result_cls.objects.return_value = results_qs

        res = self.client.get("/events/evt-results/results")

        assert res.status_code == 200
        payload = res.json()
        assert payload["event_id"] == "evt-results"
        assert payload["format"] == "double_elimination"
        assert len(payload["results"]) == 1
        assert payload["results"][0]["racer_name"] == "Alex Rider"
        assert payload["results"][0]["placement"] == 1
        assert payload["results"][0]["class_key"] == "pro_stock"

    @patch("server.routes.event.Event")
    def test_posted_event_results_endpoint_returns_empty(self, mock_event_cls):
        event = MagicMock()
        event.id = "evt-posted"
        event.event_status = EventStatus.POSTED.value
        event.format = "double_elimination"
        mock_event_cls.objects.return_value.first.return_value = event

        res = self.client.get("/events/evt-posted/results")

        assert res.status_code == 200
        assert res.json()["results"] == []

    @patch("server.routes.event.Event")
    def test_event_results_endpoint_404_when_missing(self, mock_event_cls):
        mock_event_cls.objects.return_value.first.return_value = None

        res = self.client.get("/events/missing-event/results")

        assert res.status_code == 404


# ------------------------------------------------------------------
# 6. Racer history and career stats
# ------------------------------------------------------------------


class TestRacerHistoryAndStats:
    def setup_method(self):
        app = FastAPI()
        app.include_router(racer_router)
        self.client = TestClient(app)

    @patch("server.routes.racer.EventResult")
    @patch("server.routes.racer.Racer")
    def test_no_results_returns_empty_history_and_zero_stats(
        self, mock_racer_cls, mock_result_cls
    ):
        racer = MagicMock()
        mock_racer_cls.objects.return_value.first.return_value = racer
        mock_result_cls.objects.return_value = _mock_event_results_query([])

        history = self.client.get("/racers/racer-1/history")
        stats = self.client.get("/racers/racer-1/career-stats")

        assert history.status_code == 200
        assert history.json() == []
        body = stats.json()
        assert body["events_attended"] == 0
        assert body["total_races"] == 0
        assert body["wins"] == 0
        assert body["losses"] == 0
        assert body["win_percentage"] == 0.0
        assert body["podium_finishes"] == 0
        assert body["best_finish"] is None
        assert body["average_finish"] is None

    @patch("server.routes.racer.EventResult")
    @patch("server.routes.racer.Racer")
    def test_multiple_completed_events_return_accurate_history_and_stats(
        self, mock_racer_cls, mock_result_cls
    ):
        racer = MagicMock()
        mock_racer_cls.objects.return_value.first.return_value = racer

        event_a = SimpleNamespace(
            id="evt-a",
            name="Spring Nationals",
            start_date=datetime(2026, 4, 1, tzinfo=UTC),
            event_status=EventStatus.COMPLETED.value,
        )
        event_b = SimpleNamespace(
            id="evt-b",
            name="Summer Nationals",
            start_date=datetime(2026, 7, 1, tzinfo=UTC),
            event_status=EventStatus.COMPLETED.value,
        )
        posted_event = SimpleNamespace(
            id="evt-posted",
            name="Future Event",
            event_status=EventStatus.POSTED.value,
        )

        results = [
            SimpleNamespace(
                event=event_a,
                class_key="pro_stock",
                class_name="Pro Stock",
                pwc_identifier="42",
                placement=1,
                wins=3,
                losses=0,
            ),
            SimpleNamespace(
                event=event_b,
                class_key="pro_spec",
                class_name="Pro Spec",
                pwc_identifier="42",
                placement=3,
                wins=1,
                losses=1,
            ),
            SimpleNamespace(
                event=posted_event,
                class_key="pro_stock",
                class_name="Pro Stock",
                pwc_identifier="42",
                placement=5,
                wins=0,
                losses=0,
            ),
        ]
        mock_result_cls.objects.return_value = _mock_event_results_query(results)

        history = self.client.get("/racers/racer-1/history")
        stats = self.client.get("/racers/racer-1/career-stats")

        assert history.status_code == 200
        assert len(history.json()) == 2
        assert history.json()[0]["event_name"] == "Spring Nationals"
        assert history.json()[0]["placement"] == 1
        assert history.json()[1]["class_name"] == "Pro Spec"

        body = stats.json()
        assert body["events_attended"] == 2
        assert body["total_races"] == 5
        assert body["wins"] == 4
        assert body["losses"] == 1
        assert body["win_percentage"] == 80.0
        assert body["podium_finishes"] == 2
        assert body["best_finish"] == 1
        assert body["average_finish"] == 2.0

    @patch("server.routes.racer.EventResult")
    @patch("server.routes.racer.Racer")
    def test_zero_races_win_percentage_is_safe(self, mock_racer_cls, mock_result_cls):
        racer = MagicMock()
        mock_racer_cls.objects.return_value.first.return_value = racer
        event = SimpleNamespace(
            id="evt-speed",
            event_status=EventStatus.COMPLETED.value,
        )
        results = [
            SimpleNamespace(
                event=event,
                class_key="top_speed",
                class_name="Top Speed",
                pwc_identifier="99",
                placement=2,
                wins=0,
                losses=0,
            )
        ]
        mock_result_cls.objects.return_value = _mock_event_results_query(results)

        stats = self.client.get("/racers/racer-1/career-stats")

        assert stats.status_code == 200
        assert stats.json()["win_percentage"] == 0.0
        assert stats.json()["total_races"] == 0
