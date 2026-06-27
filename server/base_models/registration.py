from datetime import date, datetime
from typing import List, Optional

from pydantic import BaseModel, computed_field

from server.base_models import MongoReadModel
from server.base_models.event import EventBase
from core.models.hydrodrags import HydroDragsConfig
from core.services.dashboard_metrics import PricingConfig
from core.services.registration_payment_status import resolve_registration_payment_info
from core.services.waiver_service import has_signed_event_waiver
from server.base_models.paypal import PayPalCheckoutRead
from server.base_models.racer import RacerBase


class EventRegistrationBase(MongoReadModel):
    id: str
    event: str
    racer: str
    pwc_identifier: str

    class_key: str
    class_name: str
    price: float

    losses: int
    top_speed: Optional[float]
    speed_updated_at: Optional[datetime]
    is_paid: bool
    created_at: datetime

    payment: Optional[str] = None  # paypal_checkout id

    racer_model: Optional[RacerBase] = None

    @computed_field
    @property
    def has_valid_waiver(self) -> bool:
        if self.racer_model and self.event:
            return has_signed_event_waiver(self.event, self.racer_model.id)
        return False

    @computed_field
    @property
    def is_of_age(self) -> bool:
        return bool(self.racer_model and self.racer_model.is_of_age)

    @computed_field
    @property
    def has_ihra_membership(self) -> bool:
        return bool(self.racer_model and self.racer_model.membership_number)

    @computed_field
    @property
    def is_eliminated(self) -> bool:
        return self.losses >= 2

# ==========================================================
# DB / INTERNAL BASE (IDs ONLY)
# ==========================================================


class EventRegistrationDBBase(MongoReadModel):
    id: str

    event: str
    racer: str
    payment: Optional[str] = None

    pwc_identifier: str
    class_key: str
    class_name: str
    price: float

    losses: int
    top_speed: Optional[float]
    speed_updated_at: Optional[datetime]
    is_paid: bool
    created_at: datetime


class EventRegistrationCreate(BaseModel):
    pwc_id: str
    class_keys: List[str]


# ==========================================================
# ADMIN RESPONSE MODEL (FULLY HYDRATED)
# ==========================================================

class EventRegistrationAdminBase(MongoReadModel):
    id: str

    pwc_identifier: str
    class_key: str
    class_name: str
    price: float

    losses: int
    top_speed: Optional[float]
    speed_updated_at: Optional[datetime]
    is_paid: bool
    created_at: datetime

    racer: RacerBase
    event: EventBase
    payment: Optional[PayPalCheckoutRead] = None

    payment_status: str = "pending"
    payment_status_label: str = "Pending"
    amount_collected: float = 0.0
    list_price: float = 0.0
    discount_applied: float = 0.0
    promo_code: Optional[str] = None
    registration_source: str = "mobile"
    admin_payment_method: Optional[str] = None
    qr_code: Optional[str] = None

    @computed_field
    @property
    def has_valid_waiver(self) -> bool:
        return has_signed_event_waiver(self.event, self.racer)

    @computed_field
    @property
    def is_of_age(self) -> bool:
        return bool(self.racer and self.racer.is_of_age)

    @computed_field
    @property
    def has_ihra_membership(self) -> bool:
        return bool(self.racer and self.racer.membership_number)

    @computed_field
    @property
    def is_eliminated(self) -> bool:
        return self.losses >= 2

    @classmethod
    def from_mongo(cls, document):
        config_doc = HydroDragsConfig.get()
        pricing = PricingConfig(
            ihra_membership_price=float(config_doc.ihra_membership_price or 0),
            spectator_single_day_price=float(
                config_doc.spectator_single_day_price or 0
            ),
            spectator_weekend_price=float(config_doc.spectator_weekend_price or 0),
        )
        pay_info = resolve_registration_payment_info(
            document, config=pricing, event=getattr(document, "event", None)
        )
        return cls(
            id=str(document.id),
            pwc_identifier=document.pwc_identifier,
            class_key=document.class_key,
            class_name=document.class_name,
            price=float(document.price),
            losses=document.losses,
            top_speed=document.top_speed,
            speed_updated_at=document.speed_updated_at,
            is_paid=document.is_paid,
            created_at=document.created_at,
            racer=RacerBase.from_mongo(document.racer),
            event=EventBase.from_mongo(document.event),
            payment=(
                PayPalCheckoutRead.from_mongo(document.payment)
                if getattr(document, "payment", None)
                else None
            ),
            payment_status=pay_info.payment_status,
            payment_status_label=pay_info.payment_status_label,
            amount_collected=pay_info.amount_collected,
            list_price=pay_info.list_price,
            discount_applied=pay_info.discount_applied,
            promo_code=pay_info.promo_code,
            registration_source=str(
                getattr(document, "registration_source", None) or "mobile"
            ),
            admin_payment_method=getattr(document, "admin_payment_method", None),
            qr_code=getattr(document, "qr_code", None),
        )


class AdminCreateRegistrationRequest(BaseModel):
    event_id: str
    racer_id: str
    pwc_id: str
    class_keys: List[str]
    payment_method: str = "complimentary"  # paypal | cash | check | complimentary
    mark_paid: bool = True
    promo_code: Optional[str] = None
    notes: Optional[str] = None
    send_qr_email: bool = True


class AdminTransferRegistrationRequest(BaseModel):
    """Move a registration to a different racer (same payment/QR preserved)."""

    racer_id: str
    pwc_id: str
    event_id: Optional[str] = None
    class_key: Optional[str] = None
    send_qr_email: bool = False


# ==========================================================
# CLIENT RESPONSE MODEL (FULLY HYDRATED — SAME AS ADMIN)
# ==========================================================

class EventRegistrationAdminUpdate(BaseModel):
    """Admin patch payload for event registrations."""

    losses: Optional[int] = None
    is_paid: Optional[bool] = None

    # Optional: top-speed editing for speed-format events.
    top_speed: Optional[float] = None
    speed_updated_at: Optional[datetime] = None

    # Optional: directly toggle the linked PayPal checkout captured state.
    # Prefer `is_paid` in the admin UI — it also syncs capture on the linked checkout.
    payment_is_captured: Optional[bool] = None

    # Move / re-target registration (validated against event classes and racer PWCs).
    event_id: Optional[str] = None
    class_key: Optional[str] = None
    pwc_id: Optional[str] = None
    # Legacy / admin: store raw identifier when it is not a PWC document id (e.g. older data).
    pwc_identifier: Optional[str] = None


class EventRegistrationClientBase(MongoReadModel):
    id: str

    pwc_identifier: str
    class_key: str
    class_name: str
    price: float

    losses: int
    top_speed: Optional[float] = None
    speed_updated_at: Optional[datetime] = None
    is_paid: bool
    created_at: datetime

    racer: RacerBase
    event: EventBase
    payment: Optional[PayPalCheckoutRead] = None

    @computed_field
    @property
    def has_valid_waiver(self) -> bool:
        return has_signed_event_waiver(self.event, self.racer)

    @computed_field
    @property
    def is_of_age(self) -> bool:
        return self.racer.is_of_age

    @computed_field
    @property
    def has_ihra_membership(self) -> bool:
        return bool(self.racer.membership_number)

    @computed_field
    @property
    def is_eliminated(self) -> bool:
        return self.losses >= 2

    @classmethod
    def from_mongo(cls, document):
        return cls(
            id=str(document.id),
            pwc_identifier=document.pwc_identifier,
            class_key=document.class_key,
            class_name=document.class_name,
            price=float(document.price),
            losses=document.losses,
            is_paid=document.is_paid,
            created_at=document.created_at,
            racer=RacerBase.from_mongo(document.racer),
            event=EventBase.from_mongo(document.event),
            payment=(
                PayPalCheckoutRead.from_mongo(document.payment)
                if getattr(document, "payment", None)
                else None
            ),
        )