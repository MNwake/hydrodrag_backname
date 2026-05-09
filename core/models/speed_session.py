from mongoengine import (
    ReferenceField,
    StringField,
    DateTimeField,
    IntField,
    FloatField,
    ListField,
    EmbeddedDocument,
    EmbeddedDocumentField,
)

from core.models import BaseDocument
from core.models.event import Event


class SpeedRankingEntry(EmbeddedDocument):
    registration_id = StringField(required=True)
    top_speed = FloatField(required=True)
    place = IntField(required=True)


class SpeedSession(BaseDocument):
    event = ReferenceField(Event, required=True)
    class_key = StringField(required=True)

    # Timing
    started_at = DateTimeField()
    stopped_at = DateTimeField()
    paused_at = DateTimeField()

    duration_seconds = IntField(required=True)
    total_paused_seconds = IntField(default=0)

    # Results snapshot (derived, cached)
    rankings = ListField(EmbeddedDocumentField(SpeedRankingEntry))

    meta = {
        "collection": "speed_sessions",
        "indexes": [
            {
                "fields": ["event", "class_key"],
                "unique": True,
                # Stable name; legacy default index event_1_class_key_1 is dropped on
                # startup (see core.database._migrate_speed_session_indexes).
                "name": "uq_speed_session_event_class",
            },
        ],
    }
