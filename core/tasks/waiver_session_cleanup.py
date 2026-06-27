"""Scheduled cleanup for expired and abandoned waiver sessions."""

from __future__ import annotations

import logging

from core.models.waiver_session import WaiverSession
from core.services.file_storage_service import FileStorageService
from core.services.waiver_service import _session_is_expired
from utils import utcnow

logger = logging.getLogger(__name__)


def cleanup_waiver_sessions() -> dict[str, int]:
    """Remove expired/abandoned sessions and their temp upload directories."""
    removed = 0
    expired_marked = 0

    for session in WaiverSession.objects(status="active"):
        if _session_is_expired(session.expires_at):
            session.status = "expired"
            session.save()
            expired_marked += 1

    for session in WaiverSession.objects(status__in=["expired", "abandoned"]):
        session_id = str(session.id)
        FileStorageService.delete_temp_directory(session_id)
        session.delete()
        removed += 1

    if removed or expired_marked:
        logger.info(
            "Waiver session cleanup: expired_marked=%s removed=%s",
            expired_marked,
            removed,
        )

    return {"expired_marked": expired_marked, "removed": removed}
