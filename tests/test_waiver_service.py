"""Tests for waiver session lifecycle and Evidence Package signing."""

from datetime import timedelta
from io import BytesIO
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

from core.constants.government_id_type import GovernmentIdType
from core.models.waiver_session import WaiverSession, SESSION_TTL_DAYS
from core.services.file_storage_service import FileStorageService
from core.services.waiver_service import (
    WaiverService,
    _session_is_expired,
    has_signed_event_waiver,
    registration_is_eligible,
)
from utils import utcnow


class TestFileStorageService:
    def test_sha256_stable(self):
        data = b"test-bytes"
        assert FileStorageService.sha256(data) == FileStorageService.sha256(data)
        assert len(FileStorageService.sha256(data)) == 64

    def test_temp_store_and_delete(self, tmp_path, monkeypatch):
        import core.services.file_storage_service as fss

        monkeypatch.setattr(fss, "PRIVATE_ROOT", tmp_path / "private")
        key = FileStorageService.store_temp("sess1", "test.jpg", b"img")
        assert FileStorageService.get_path(key).exists()
        FileStorageService.delete_temp_directory("sess1")
        assert not (tmp_path / "private" / "temp-waivers" / "sess1").exists()

    def test_promote_temp_to_permanent(self, tmp_path, monkeypatch):
        import core.services.file_storage_service as fss

        monkeypatch.setattr(fss, "PRIVATE_ROOT", tmp_path / "private")
        front_key = FileStorageService.store_temp("sess2", "government_id_front_x.jpg", b"front")
        promoted = FileStorageService.promote_temp_to_permanent(
            "sess2",
            "waiver1",
            {"government_id_front": front_key},
        )
        assert "government_id_front" in promoted
        assert FileStorageService.get_path(promoted["government_id_front"]).exists()
        assert not (tmp_path / "private" / "temp-waivers" / "sess2").exists()


class TestWaiverSessionModel:
    def test_default_expires_at_30_days(self):
        exp = WaiverSession.default_expires_at()
        delta = exp - utcnow()
        assert SESSION_TTL_DAYS - 1 <= delta.days <= SESSION_TTL_DAYS

    def test_session_is_expired_handles_naive_mongo_datetime(self):
        from datetime import datetime

        assert _session_is_expired(datetime(2020, 1, 1)) is True
        assert _session_is_expired(utcnow() + timedelta(days=1)) is False


class TestExtFromUpload:
    def test_ext_from_upload_uses_allowed_extensions(self):
        from core.services.waiver_service import _ext_from_upload

        assert _ext_from_upload("photo.JPG", default=".jpg") == ".jpg"
        assert _ext_from_upload("scan.pdf", default=".jpg") == ".jpg"
        assert _ext_from_upload(None, default=".png") == ".png"


class TestRegistrationEligibility:
    def test_not_eligible_without_payment(self):
        reg = SimpleNamespace(is_paid=False, event="e1", racer="r1")
        with patch(
            "core.services.waiver_service.has_signed_event_waiver",
            return_value=True,
        ):
            assert registration_is_eligible(reg) is False

    def test_not_eligible_without_waiver(self):
        reg = SimpleNamespace(is_paid=True, event="e1", racer="r1")
        with patch(
            "core.services.waiver_service.has_signed_event_waiver",
            return_value=False,
        ):
            assert registration_is_eligible(reg) is False

    def test_eligible_when_paid_and_waiver(self):
        reg = SimpleNamespace(is_paid=True, event="e1", racer="r1")
        with patch(
            "core.services.waiver_service.has_signed_event_waiver",
            return_value=True,
        ):
            assert registration_is_eligible(reg) is True


class TestManualWaiverHelpers:
    def test_event_is_completed(self):
        from core.services.waiver_service import event_is_completed

        event = SimpleNamespace(event_status="completed", registration_status=None)
        assert event_is_completed(event) is True

        event = SimpleNamespace(event_status="posted", registration_status=None)
        assert event_is_completed(event) is False
