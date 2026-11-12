from datetime import timezone

from mongoengine.errors import DoesNotExist, FieldDoesNotExist
from pydantic import BaseModel, Field, EmailStr
from typing import List, Dict, Optional

from server.base_models import MongoReadModel
from server.base_models.event import EventBase
from server.base_models.racer import RacerBase


class CheckoutClassEntry(BaseModel):
    class_key: str = Field(..., min_length=1, example="pro_spec")
    pwc_id: str = Field(..., min_length=1, example="Yamaha")


class CheckoutCreateRequest(BaseModel):
    class_entries: List[CheckoutClassEntry]
    purchase_ihra_membership: bool = False
    spectator_single_day_passes: int = Field(default=0, ge=0, le=50)
    spectator_weekend_passes: int = Field(default=0, ge=0, le=50)
    promo_code: Optional[str] = None

class CheckoutCreateResponse(BaseModel):
    paypal_order_id: str
    approval_url: str
    amount: float


class PayPalCaptureRequest(BaseModel):
    paypal_order_id: str

class CheckoutCaptureRequest(BaseModel):
    paypal_order_id: str = Field(min_length=1)

class PayPalCaptureResponse(BaseModel):
    paypal_order_id: str

    status: str
    amount: float
    currency: str

class PayPalLink(BaseModel):
    href: str
    rel: str
    method: str | None = None


class PayPalOrderResponse(BaseModel):
    id: str
    status: str
    links: list[PayPalLink]


class SpectatorCheckoutCreateRequest(BaseModel):
    purchaser_name: str = Field(min_length=1, max_length=120)
    purchaser_phone: str = Field(min_length=1, max_length=32)
    purchaser_email: EmailStr
    purchaser_zip: Optional[str] = None
    spectator_single_day_passes: int = Field(default=0, ge=0, le=50)
    spectator_weekend_passes: int = Field(default=0, ge=0, le=50)
    event_id: Optional[str] = None



class PayPalCheckoutRead(MongoReadModel):
    id: str
    paypal_order_id: str
    checkout_type: Optional[str] = None

    event: Optional[EventBase] = None
    racer: Optional[RacerBase] = None

    purchaser_name: Optional[str] = None
    purchaser_email: Optional[str] = None
    class_entries: Dict[str, str] = Field(default_factory=dict)
    spectator_single_day_passes: int = 0
    spectator_weekend_passes: int = 0
    purchase_ihra_membership: bool = False
    total_amount: float = 0.0

    is_captured: bool
    status: Optional[str] = None
    created_at: Optional[str] = None
    captured_at: Optional[str] = None

    @staticmethod
    def _utc_iso(dt) -> Optional[str]:
        if not dt:
            return None
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        else:
            dt = dt.astimezone(timezone.utc)
        return dt.isoformat().replace("+00:00", "Z")

    @staticmethod
    def _ref(document, field: str):
        try:
            return getattr(document, field, None)
        except (DoesNotExist, FieldDoesNotExist):
            return None

    @classmethod
    def from_mongo(cls, document):
        if not document:
            return None

        event = cls._ref(document, "event")
        racer = cls._ref(document, "racer")

        return cls(
            id=str(document.id),
            paypal_order_id=document.paypal_order_id,
            checkout_type=getattr(document, "checkout_type", None),
            event=EventBase.from_mongo(event) if event else None,
            racer=RacerBase.from_mongo(racer) if racer else None,
            purchaser_name=getattr(document, "purchaser_name", None),
            purchaser_email=getattr(document, "purchaser_email", None),
            class_entries=dict(getattr(document, "class_entries", None) or {}),
            spectator_single_day_passes=document.spectator_single_day_passes or 0,
            spectator_weekend_passes=document.spectator_weekend_passes or 0,
            purchase_ihra_membership=bool(
                getattr(document, "purchase_ihra_membership", False)
            ),
            total_amount=float(getattr(document, "total_amount", 0) or 0),
            is_captured=document.is_captured,
            status=getattr(document, "status", None),
            created_at=cls._utc_iso(getattr(document, "created_at", None)),
            captured_at=cls._utc_iso(getattr(document, "captured_at", None)),
        )