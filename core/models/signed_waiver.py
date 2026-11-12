"""Immutable event-scoped waiver Evidence Package (created only on successful sign)."""

import logging

from mongoengine import (
    BooleanField,
    DateTimeField,
    FloatField,
    IntField,
    ReferenceField,
    StringField,
)

from pymongo.errors import OperationFailure

from core.models import BaseDocument
from core.models.event import Event
from core.models.racer import Racer

logger = logging.getLogger(__name__)

SIGNED_WAIVER_EVENT_RACER_INDEX = "event_1_racer_1"


class SignedWaiver(BaseDocument):
    """Permanent legal evidence package — one per (event, racer)."""

    event = ReferenceField(Event, required=True, reverse_delete_rule=2)
    racer = ReferenceField(Racer, required=True, reverse_delete_rule=2)

    waiver_version = IntField(required=True)
    waiver_text = StringField(required=True)
    waiver_sha256 = StringField(required=True)

    government_id_type = StringField(required=True)
    government_id_front_storage_key = StringField(required=True)
    government_id_back_storage_key = StringField(null=True)
    government_id_front_sha256 = StringField(required=True)
    government_id_back_sha256 = StringField(null=True)

    selfie_photo_storage_key = StringField(required=True)
    selfie_sha256 = StringField(required=True)

    typed_legal_name = StringField(required=True)
    drawn_signature_storage_key = StringField(required=True)
    signature_sha256 = StringField(required=True)
    confirmed_identity = BooleanField(required=True)
    confirmed_read = BooleanField(required=True)

    signed_at_utc = DateTimeField(required=True)
    device_timestamp = DateTimeField(null=True)
    timezone_name = StringField(null=True)
    timezone_offset_minutes = IntField(null=True)

    ip_address = StringField(null=True)
    user_agent = StringField(null=True)
    platform = StringField(null=True)
    operating_system = StringField(null=True)
    app_version = StringField(null=True)
    build_number = StringField(null=True)
    device_model = StringField(null=True)
    locale = StringField(null=True)

    gps_available = BooleanField(default=False)
    gps_latitude = FloatField(null=True)
    gps_longitude = FloatField(null=True)

    event_id = StringField(required=True)
    event_name = StringField(required=True)
    event_start_date = DateTimeField(required=True)
    event_end_date = DateTimeField(null=True)
    venue_name = StringField(null=True)
    venue_address = StringField(null=True)

    authenticated_email = StringField(null=True)
    authenticated_phone = StringField(null=True)

    # Set when a newer waiver replaces this one (manual re-sign from account).
    superseded_at = DateTimeField(null=True)
    superseded_by = ReferenceField("SignedWaiver", null=True)

    meta = {
        "collection": "signed_waivers",
        "indexes": [
            ("event", "racer"),
            "racer",
            "signed_at_utc",
            "superseded_at",
        ],
    }


def repair_signed_waiver_indexes() -> None:
    """Recreate event+racer index when Mongo already has that name with other options."""
    try:
        SignedWaiver.ensure_indexes()
    except OperationFailure as exc:
        if exc.code != 85 or SIGNED_WAIVER_EVENT_RACER_INDEX not in str(exc):
            raise
        logger.warning(
            "Dropping conflicting signed_waivers index %s",
            SIGNED_WAIVER_EVENT_RACER_INDEX,
        )
        SignedWaiver._get_collection().drop_index(SIGNED_WAIVER_EVENT_RACER_INDEX)
        SignedWaiver.ensure_indexes()
