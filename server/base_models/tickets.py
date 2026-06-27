from datetime import datetime
from typing import Literal, Optional

from pydantic import BaseModel, EmailStr, Field, model_validator

from core.services.ticket_attendee import read_attendee_category
from server.base_models import MongoReadModel
from server.base_models.event import EventBase
from server.base_models.paypal import PayPalCheckoutRead
from server.base_models.racer import RacerBase


class SpectatorTicketBase(MongoReadModel):
    id: str

    # references (IDs only by default)
    event: Optional[str] = None
    racer: Optional[str] = None
    payment: Optional[str] = None

    # purchaser info
    purchaser_name: str
    purchaser_phone: str = ""
    purchaser_email: Optional[str] = None

    ticket_code: str
    ticket_type: str  # "single_day" | "weekend"
    attendee_category: str = "spectator"  # spectator | vendor | sponsor | vip

    is_used: bool
    used_at: Optional[datetime]
    created_at: datetime

    @classmethod
    def from_mongo(cls, document):
        data = super().from_mongo(document)

        return data.model_copy(
            update={
                "attendee_category": read_attendee_category(document),
                "event": (
                    str(document.event.id)
                    if getattr(document, "event", None)
                    else None
                ),
                "racer": (
                    str(document.racer.id)
                    if getattr(document, "racer", None)
                    else None
                ),
                "payment": (
                    str(document.payment.id)
                    if getattr(document, "payment", None)
                    else None
                ),
            }
        )


class SpectatorTicketAdminBase(SpectatorTicketBase):
    event: Optional[EventBase] = None
    racer: Optional[RacerBase] = None
    payment: Optional[PayPalCheckoutRead] = None

    @classmethod
    def from_mongo(cls, document):
        base = super().from_mongo(document)

        return base.model_copy(
            update={
                "event": (
                    EventBase.from_mongo(document.event)
                    if getattr(document, "event", None)
                    else None
                ),
                "racer": (
                    RacerBase.from_mongo(document.racer)
                    if getattr(document, "racer", None)
                    else None
                ),
                "payment": (
                    PayPalCheckoutRead.from_mongo(document.payment)
                    if getattr(document, "payment", None)
                    else None
                ),
            }
        )


class AdminCreateSpectatorTicketRequest(BaseModel):
    """Admin-issued complimentary tickets (no purchase). Category is admin-only."""

    ticket_type: Literal["single_day", "weekend"]
    quantity: int = Field(default=1, ge=1, le=50)
    purchaser_name: str = Field(min_length=1, max_length=200)
    purchaser_phone: Optional[str] = Field(default=None, max_length=50)
    purchaser_email: Optional[EmailStr] = None
    send_email: bool = True
    attendee_category: Literal["spectator", "vendor", "sponsor", "vip"] = "spectator"
    event_id: Optional[str] = None

    @model_validator(mode="after")
    def require_email_when_sending(self):
        if self.send_email and not self.purchaser_email:
            raise ValueError("purchaser_email is required when send_email is true")
        return self


class AdminUpdateTicketCategoryRequest(BaseModel):
    """Admin-only: change attendee category on an existing ticket."""

    attendee_category: Literal["spectator", "vendor", "sponsor", "vip"]


class AdminCreateSpectatorTicketResponse(BaseModel):
    tickets: list[SpectatorTicketBase]
    email_sent: bool
    email_error: Optional[str] = None


class ResendTicketEmailRequest(BaseModel):
    ticket_code: str = Field(min_length=1, max_length=80)
    to_email: Optional[EmailStr] = None


class ResendTicketEmailResponse(BaseModel):
    email_sent: bool
    to_email: str
    email_error: Optional[str] = None
