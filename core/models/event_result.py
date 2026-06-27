from mongoengine import (
    DateTimeField,
    FloatField,
    IntField,
    ReferenceField,
    StringField,
)

from core.models import BaseDocument
from core.models.event import Event
from core.models.racer import Racer


class EventResult(BaseDocument):
    event = ReferenceField(Event, required=True)
    racer = ReferenceField(Racer, required=True)
    class_key = StringField(required=True)
    class_name = StringField(required=True)
    pwc_identifier = StringField()
    placement = IntField(required=True)
    wins = IntField(default=0)
    losses = IntField(default=0)
    rounds_completed = IntField(default=0)
    top_speed = FloatField(default=0)
    format = StringField(required=True)
    finalized_at = DateTimeField()

    meta = {
        "collection": "event_results",
        "indexes": [
            ("event", "racer", "class_key"),
            ("racer", "event"),
            ("event", "class_key", "placement"),
        ],
    }
