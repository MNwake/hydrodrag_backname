from mongoengine import (
    ReferenceField,
    StringField,
    BooleanField,
    DateTimeField,
)
from core.models import BaseDocument
from core.models.event import Event
from core.models.racer import Racer
from core.models.paypal import PayPalCheckout
from datetime import datetime
import uuid

from utils import utcnow

# Mobile app always creates tickets with default category "spectator".
# vendor / sponsor / vip are set only via admin portal APIs.
DEFAULT_ATTENDEE_CATEGORY = "spectator"


class SpectatorTicket(BaseDocument):
    event = ReferenceField(Event, null=True)

    # Optional linkage
    racer = ReferenceField(Racer, null=True)
    payment = ReferenceField(PayPalCheckout, null=True)

    purchaser_name = StringField(required=True)
    purchaser_phone = StringField(required=False, default="")
    purchaser_email = StringField(null=True)

    ticket_code = StringField(
        required=True,
        unique=True,
        default=lambda: uuid.uuid4().hex,
    )

    ticket_type = StringField(
        choices=("single_day", "weekend"),
        required=True,
    )

    attendee_category = StringField(
        choices=("spectator", "vendor", "sponsor", "vip"),
        default=DEFAULT_ATTENDEE_CATEGORY,
    )

    is_used = BooleanField(default=False)
    used_at = DateTimeField(null=True)

    def mark_used(self):
        if self.is_used:
            return
        self.is_used = True
        self.used_at = utcnow()
        self.save()

    meta = {
        "collection": "spectator_tickets",
        "indexes": [
            "ticket_code",
            "attendee_category",
            ("event", "is_used"),
            ("purchaser_phone", "event"),
            ("payment",),
        ],
    }