import logging
import uuid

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


_QR_CODE_INDEX = "qr_code_1"


def _migrate_event_registration_qr_codes() -> None:
    """
    Legacy rows may have qr_code null/empty. A non-sparse unique index rejects
    multiple nulls when ensure_indexes runs. Backfill missing codes, then ensure
    the sparse unique index from EventRegistration meta.
    """
    from core.models.registration import EventRegistration

    db = get_db()
    coll_name = EventRegistration._meta.get("collection", "event_registrations")
    if coll_name not in db.list_collection_names():
        EventRegistration.ensure_indexes()
        return

    coll = db[coll_name]
    missing = {
        "$or": [
            {"qr_code": {"$exists": False}},
            {"qr_code": None},
            {"qr_code": ""},
        ]
    }
    for doc in coll.find(missing, projection={"_id": 1}):
        coll.update_one(
            {"_id": doc["_id"]},
            {"$set": {"qr_code": uuid.uuid4().hex}},
        )

    try:
        for idx in coll.list_indexes():
            if idx.get("name") == _QR_CODE_INDEX and not idx.get("sparse"):
                coll.drop_index(_QR_CODE_INDEX)
                break
    except PyMongoError as exc:
        logging.getLogger(__name__).warning(
            "Could not drop legacy event_registrations qr_code index: %s", exc
        )

    EventRegistration.ensure_indexes()


def payment_id_index_needs_replace(index: dict) -> bool:
    """True when a payment_id index still rejects multiple nulls."""
    key = dict(index.get("key") or {})
    if key != {"payment_id": 1}:
        return False
    partial = index.get("partialFilterExpression") or {}
    type_spec = partial.get("payment_id") if isinstance(partial, dict) else None
    type_value = type_spec.get("$type") if isinstance(type_spec, dict) else None
    return not (
        index.get("unique") is True
        and type_value in ("string", 2)
        and not index.get("sparse")
    )


def _migrate_paypal_checkout_payment_id_index() -> None:
    """
    MongoEngine writes a missing payment_id as null. A unique index, sparse or
    not, stores that null, so the second checkout without a PayPal payment
    raises E11000. Replace it with a partial unique index on string ids.
    """
    from core.models.paypal import PayPalCheckout

    db = get_db()
    coll_name = PayPalCheckout._meta.get("collection", "paypal_checkouts")
    if coll_name in db.list_collection_names():
        coll = db[coll_name]
        try:
            for idx in coll.list_indexes():
                if not payment_id_index_needs_replace(idx):
                    continue
                coll.drop_index(idx["name"])
                break
        except PyMongoError as exc:
            logging.getLogger(__name__).warning(
                "Could not replace paypal_checkouts payment_id index: %s", exc
            )

    PayPalCheckout.ensure_indexes()


def _migrate_racer_membership_index() -> None:
    from core.models.racer import Racer

    Racer.ensure_indexes()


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
        _migrate_event_registration_qr_codes()
        _migrate_paypal_checkout_payment_id_index()
        _migrate_racer_membership_index()