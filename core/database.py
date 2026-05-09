import logging

from mongoengine import connect, disconnect
from mongoengine.connection import get_db
from pymongo.errors import PyMongoError

from core.config.settings import Settings

_LEGACY_SPEED_SESSION_COMPOUND = "event_1_class_key_1"
_SPEED_SESSION_COMPOUND_KEY = {"event": 1, "class_key": 1}


def _migrate_speed_session_indexes() -> None:
    """
    Older DBs have a non-unique compound index named event_1_class_key_1. MongoDB
    rejects creating the unique index on the same key pattern until the legacy
    index is dropped.
    """
    from core.models.speed_session import SpeedSession

    db = get_db()
    coll_name = SpeedSession._meta.get("collection", "speed_sessions")

    if coll_name in db.list_collection_names():
        coll = db[coll_name]
        try:
            for idx in coll.list_indexes():
                if idx.get("name") != _LEGACY_SPEED_SESSION_COMPOUND:
                    continue
                if dict(idx.get("key") or {}) == _SPEED_SESSION_COMPOUND_KEY:
                    coll.drop_index(_LEGACY_SPEED_SESSION_COMPOUND)
                break
        except PyMongoError as exc:
            logging.getLogger(__name__).warning(
                "Could not drop legacy speed_sessions index: %s", exc
            )

    SpeedSession.ensure_indexes()


class Database:
    def __init__(self, settings: Settings):
        self._settings = settings
        self._connected = False

    def connect(self) -> None:
        if self._connected:
            return

        connect(
            host=self._settings.database_url,
            serverSelectionTimeoutMS=3000,  # fast fail
        )
        self._connected = True
        self.cleanup()

    def disconnect(self) -> None:
        if self._connected:
            disconnect()
            self._connected = False

    def health_check(self) -> dict:
        """
        Verifies MongoDB connectivity via ping command.
        """
        try:
            from mongoengine.connection import get_db

            db = get_db()
            db.command("ping")

            return {
                "status": "ok",
                "database": db.name,
            }

        except PyMongoError as e:
            return {
                "status": "error",
                "error": str(e),
            }

    def cleanup(self) -> None:
        _migrate_speed_session_indexes()