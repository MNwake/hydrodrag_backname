"""Temporary waiver session for in-progress event waiver signing."""

from datetime import timedelta

from mongoengine import (
    BooleanField,
    DateTimeField,
    ReferenceField,
    StringField,
)

from core.models import BaseDocument
from core.models.event import Event
from core.models.racer import Racer
from utils import utcnow

SESSION_TTL_DAYS = 30


class WaiverSession(BaseDocument):
    event = ReferenceField(Event, required=True, reverse_delete_rule=2)
    racer = ReferenceField(Racer, required=True, reverse_delete_rule=2)

    status = StringField(
        choices=("active", "abandoned", "expired"),
        default="active",
        required=True,
    )
    expires_at = DateTimeField(required=True)

    government_id_type = StringField(null=True)
    government_id_front_uploaded = BooleanField(default=False)
    government_id_back_uploaded = BooleanField(default=False)
    selfie_uploaded = BooleanField(default=False)

    # Temp storage keys (under assets/private/temp-waivers/{session_id}/)
    government_id_front_key = StringField(null=True)
    government_id_back_key = StringField(null=True)
    selfie_key = StringField(null=True)

    meta = {
        "collection": "waiver_sessions",
        "indexes": [
            ("event", "racer", "status"),
            "expires_at",
        ],
    }

    @classmethod
    def default_expires_at(cls):
        return utcnow() + timedelta(days=SESSION_TTL_DAYS)
