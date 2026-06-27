from __future__ import annotations

import subprocess
import sys
import threading
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

from core.models.racer import Racer
from core.services.membership_number_service import (
    COUNTER_ID,
    START,
    compute_counter_resume_value,
    ensure_membership_number,
    format_membership_number,
    is_legacy_objectid_membership,
    is_sequential_ihra_number,
    next_number,
    plan_migration_updates,
    sync_counter,
)

ROOT = Path(__file__).resolve().parents[2]
MIGRATION_SCRIPT = ROOT / "scripts" / "migrate_ihra_membership_numbers.py"

LEGACY_A = "IHRA-69bca9a0564009fc760983c9"
LEGACY_B = "IHRA-6998693a7f3bc93478703ebf"
LEGACY_C = "IHRA-6a051661112cab2f20bbe3cc"


class TestMembershipNumberHelpers:
    @pytest.mark.parametrize(
        ("value", "expected"),
        [
            (LEGACY_A, True),
            (LEGACY_B, True),
            ("IHRA-500101", False),
            ("IHRA-101496", False),
            ("IHRA-TEST001", False),
            ("Test123", False),
            ("ABC-42", False),
            ("", False),
            (None, False),
        ],
    )
    def test_is_legacy_objectid_membership(self, value, expected):
        assert is_legacy_objectid_membership(value) is expected

    @pytest.mark.parametrize(
        ("value", "expected"),
        [
            ("IHRA-500101", True),
            ("IHRA-000001", True),
            ("IHRA-101496", True),
            ("IHRA-TEST001", False),
            (LEGACY_A, False),
        ],
    )
    def test_is_sequential_ihra_number(self, value, expected):
        assert is_sequential_ihra_number(value) is expected

    def test_format_membership_number(self):
        assert format_membership_number(500101) == "IHRA-500101"
        assert format_membership_number(1) == "IHRA-000001"


class TestNextNumber:
    def test_sequential_generation(self):
        state = {"next": START}
        mock_coll = MagicMock()

        def fake_find_one_and_update(*_args, **_kwargs):
            current = state["next"]
            state["next"] += 1
            return {"next": current}

        mock_coll.find_one_and_update.side_effect = fake_find_one_and_update

        with patch(
            "core.services.membership_number_service._counters_collection",
            return_value=mock_coll,
        ):
            first = next_number()
            second = next_number()

        assert first == "IHRA-500101"
        assert second == "IHRA-500102"

    def test_concurrent_generation_no_duplicates(self):
        state = {"next": START}
        lock = threading.Lock()
        mock_coll = MagicMock()

        def fake_find_one_and_update(*_args, **_kwargs):
            with lock:
                current = state["next"]
                state["next"] += 1
                return {"next": current}

        mock_coll.find_one_and_update.side_effect = fake_find_one_and_update
        results: list[str] = []

        def worker() -> None:
            with patch(
                "core.services.membership_number_service._counters_collection",
                return_value=mock_coll,
            ):
                results.append(next_number())

        threads = [threading.Thread(target=worker) for _ in range(20)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()

        assert len(results) == 20
        assert len(set(results)) == 20


class TestEnsureMembershipNumber:
    def test_preserves_existing_number(self):
        racer = SimpleNamespace(
            membership_number="IHRA-500137",
            save=MagicMock(),
        )
        result = ensure_membership_number(racer)
        assert result == "IHRA-500137"
        racer.save.assert_not_called()

    def test_assigns_when_missing(self):
        racer = SimpleNamespace(membership_number=None, save=MagicMock())
        with patch(
            "core.services.membership_number_service.next_number",
            return_value="IHRA-500101",
        ):
            result = ensure_membership_number(racer)
        assert result == "IHRA-500101"
        assert racer.membership_number == "IHRA-500101"
        racer.save.assert_called_once()


class TestPlanMigrationUpdates:
    def _racer(self, _id: str, membership_number: str | None, created_at: int):
        return {
            "_id": _id,
            "membership_number": membership_number,
            "created_at": created_at,
        }

    def test_assigns_in_created_at_order(self):
        racers = [
            self._racer("a", LEGACY_B, 2),
            self._racer("b", LEGACY_A, 1),
            self._racer("c", LEGACY_C, 3),
        ]
        racers.sort(key=lambda row: row["created_at"])
        updates = plan_migration_updates(racers)
        assert [item[0] for item in updates] == ["b", "a", "c"]
        assert [item[2] for item in updates] == [
            "IHRA-500101",
            "IHRA-500102",
            "IHRA-500103",
        ]

    def test_legacy_converted(self):
        racers = [self._racer("a", LEGACY_A, 1)]
        updates = plan_migration_updates(racers)
        assert updates == [("a", LEGACY_A, "IHRA-500101")]

    def test_existing_sequential_unchanged(self):
        racers = [
            self._racer("manual", "IHRA-500137", 1),
            self._racer("legacy", LEGACY_A, 2),
        ]
        updates = plan_migration_updates(racers)
        assert len(updates) == 1
        assert updates[0][0] == "legacy"
        assert updates[0][2] == "IHRA-500101"

    def test_manual_values_unchanged(self):
        racers = [
            self._racer("t", "IHRA-TEST001", 1),
            self._racer("x", "Test123", 2),
            self._racer("y", "ABC-42", 3),
            self._racer("legacy", LEGACY_A, 4),
        ]
        updates = plan_migration_updates(racers)
        assert len(updates) == 1
        assert updates[0][0] == "legacy"

    def test_racers_without_membership_skipped(self):
        racers = [
            self._racer("empty", None, 1),
            self._racer("blank", "", 2),
            self._racer("legacy", LEGACY_A, 3),
        ]
        updates = plan_migration_updates(racers)
        assert len(updates) == 1
        assert updates[0][0] == "legacy"

    def test_partial_rerun_idempotent(self):
        racers = [
            self._racer("done", "IHRA-500101", 1),
            self._racer("legacy", LEGACY_B, 2),
        ]
        updates = plan_migration_updates(racers)
        assert len(updates) == 1
        assert updates[0] == ("legacy", LEGACY_B, "IHRA-500102")

    def test_collision_skip_to_next(self):
        racers = [
            self._racer("manual", "IHRA-500101", 1),
            self._racer("legacy", LEGACY_A, 2),
        ]
        updates = plan_migration_updates(racers)
        assert updates[0][2] == "IHRA-500102"


class TestCounterResume:
    def test_compute_counter_resume_value(self):
        mock_coll = MagicMock()
        mock_coll.find.return_value = [
            {"membership_number": "IHRA-500101"},
            {"membership_number": "IHRA-500137"},
        ]
        assert compute_counter_resume_value(mock_coll) == 500138

    def test_compute_counter_resume_value_defaults_to_start(self):
        mock_coll = MagicMock()
        mock_coll.find.return_value = []
        assert compute_counter_resume_value(mock_coll) == START

    def test_compute_counter_resume_includes_pending_numbers(self):
        mock_coll = MagicMock()
        mock_coll.find.return_value = []
        pending = ["IHRA-500101", "IHRA-500125"]
        assert compute_counter_resume_value(mock_coll, pending_membership_numbers=pending) == 500126

    def test_sync_counter_monotonic(self):
        mock_coll = MagicMock()
        with patch(
            "core.services.membership_number_service._counters_collection",
            return_value=mock_coll,
        ):
            sync_counter(500150)
        mock_coll.update_one.assert_called_once()
        args, kwargs = mock_coll.update_one.call_args
        assert args[0] == {"_id": COUNTER_ID}
        assert kwargs["upsert"] is True


class TestRacerIndex:
    def test_membership_number_sparse_unique_index(self):
        indexes = Racer._meta.get("indexes", [])
        assert any(
            idx.get("fields") == ["membership_number"]
            and idx.get("unique") is True
            and idx.get("sparse") is True
            for idx in indexes
        )


class TestMigrationScriptGuards:
    def test_rejects_production_env(self):
        result = subprocess.run(
            [sys.executable, str(MIGRATION_SCRIPT), "--local", "--env", "production"],
            cwd=str(ROOT),
            capture_output=True,
            text=True,
        )
        assert result.returncode != 0
        combined = (result.stderr + result.stdout).lower()
        assert "staging-only" in combined

    def test_rejects_production_database_uri(self):
        result = subprocess.run(
            [
                sys.executable,
                str(MIGRATION_SCRIPT),
                "--local",
                "--mongo-uri",
                "mongodb://mongodb:27017/hydrodrags",
            ],
            cwd=str(ROOT),
            capture_output=True,
            text=True,
        )
        assert result.returncode != 0
        combined = (result.stderr + result.stdout).lower()
        assert "production" in combined
