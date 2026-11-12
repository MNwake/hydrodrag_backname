from mongoengine import (
    ReferenceField,
    StringField,
    BooleanField,
    IntField,
    DateTimeField,
    DictField,
    FloatField,
    ListField,
)
from core.models import BaseDocument
from core.models.event import Event
from core.models.racer import Racer


class PayPalCheckout(BaseDocument):
    paypal_order_id = StringField(required=True, unique=True)
    # Optional. Uniqueness is a partial index so explicit nulls (admin, comp,
    # and other checkouts with no PayPal payment) do not collide.
    payment_id = StringField(null=True)
    status = StringField(null=True)
    status_history = ListField(DictField(), default=list)
    payment_type = StringField(null=True)  # registration | spectator | free_registration
    completed_at = DateTimeField(null=True)
    capture_at = DateTimeField(null=True)
    expires_at = DateTimeField(null=True)
    recovery_metadata = DictField(null=True)
    checkout_type = StringField(null=True)  # shirt, spectator, registration
    # Optional linkage
    event = ReferenceField(Event, null=True)
    racer = ReferenceField(Racer, null=True)

    # Shirt checkout (admin portal)
    shirt_size = StringField(null=True)
    shirt_quantity = IntField(null=True)
    shirt_unit_price = FloatField(null=True)
    shirt_notes = StringField(null=True)

    # Spectator-only purchaser info
    purchaser_name = StringField(null=True)
    purchaser_email = StringField(null=True)   # ✅ add this
    purchaser_phone = StringField(null=True)


    # Racer registrations
    class_entries = DictField()  # class_key → pwc_id

    # Spectator tickets
    spectator_single_day_passes = IntField(default=0)
    spectator_weekend_passes = IntField(default=0)
    spectator_attendee_category = StringField(null=True)

    # Add-ons
    purchase_ihra_membership = BooleanField(default=False)

    billing_zip = StringField(null=True)
    promo_code = StringField(null=True)
    discount_applied = FloatField(default=0.0)
    membership_discount = FloatField(default=0.0)
    total_amount = FloatField(required=True)

    is_captured = BooleanField(default=False)
    capture_processing = BooleanField(default=False)
    captured_at = DateTimeField(null=True)

    meta = {
        "collection": "paypal_checkouts",
        "indexes": [
            "paypal_order_id",
            {
                "fields": ["payment_id"],
                "unique": True,
                "partialFilterExpression": {"payment_id": {"$type": "string"}},
            },
            ("is_captured", "capture_processing"),
            ("event", "racer", "status"),
        ],
    }

    def effective_status(self) -> str:
        if self.status:
            return self.status
        if self.is_captured:
            return "completed"
        return "pending"