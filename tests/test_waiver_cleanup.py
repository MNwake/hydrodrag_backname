"""Tests for waiver session cleanup task."""

from datetime import timedelta
from unittest.mock import MagicMock, patch

from core.tasks.waiver_session_cleanup import cleanup_waiver_sessions
from utils import utcnow


class TestWaiverCleanup:
    def test_cleanup_removes_expired_and_abandoned(self):
        expired_session = MagicMock()
        expired_session.id = "exp1"
        expired_session.status = "expired"

        abandoned_session = MagicMock()
        abandoned_session.id = "abn1"
        abandoned_session.status = "abandoned"

        active_old = MagicMock()
        active_old.id = "act1"
        active_old.status = "active"
        active_old.expires_at = utcnow() - timedelta(days=1)
        active_old.save = MagicMock()

        qs_active = MagicMock()
        qs_active.__iter__ = lambda self: iter([active_old])

        qs_terminal = MagicMock()
        qs_terminal.__iter__ = lambda self: iter([expired_session, abandoned_session])

        with patch("core.tasks.waiver_session_cleanup.WaiverSession") as mock_ws:
            mock_ws.objects.side_effect = [qs_active, qs_terminal]
            with patch(
                "core.tasks.waiver_session_cleanup.FileStorageService.delete_temp_directory"
            ) as mock_del:
                result = cleanup_waiver_sessions()

        assert result["expired_marked"] == 1
        assert result["removed"] == 2
        assert mock_del.call_count == 2
        active_old.save.assert_called_once()
