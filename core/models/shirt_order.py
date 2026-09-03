from mongoengine import ReferenceField, StringField, IntField, FloatField

from core.models import BaseDocument
from core.models.event import Event
from core.models.paypal import PayPalCheckout
from core.models.racer import Racer

SHIRT_SIZES = ("XS", "S", "M", "L", "XL", "2XL", "3XL")


class ShirtOrder(BaseDocument):
    """Internal shirt sales tracker (admin-only; POS handled separately)."""

    event = ReferenceField(Event, null=True)
    purchaser_name = StringField(required=True)
    racer = ReferenceField(Racer, null=True)
    shirt_size = StringField(choices=SHIRT_SIZES, required=True)
    quantity = IntField(default=1)
    unit_price = FloatField(default=0.0)
    notes = StringField()
    created_by = StringField()
    payment = ReferenceField(PayPalCheckout, null=True)

    meta = {
        "collection": "shirt_orders",
        "indexes": ["event", "shirt_size", "created_at"],
    }
