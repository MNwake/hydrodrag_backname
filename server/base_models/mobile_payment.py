"""Pydantic models for /mobile/payments API."""

from typing import Any, Literal, Optional

from pydantic import BaseModel, EmailStr, Field


class MobileCheckoutClassEntry(BaseModel):
    class_key: str = Field(..., min_length=1)
    pwc_id: str = Field(..., min_length=1)


class MobileRegistrationQuoteRequest(BaseModel):
    payment_type: Literal["registration"] = "registration"
    event_id: str = Field(..., min_length=1)
    class_entries: list[MobileCheckoutClassEntry]
    purchase_ihra_membership: bool = False
    spectator_single_day_passes: int = Field(default=0, ge=0, le=50)
    spectator_weekend_passes: int = Field(default=0, ge=0, le=50)
    promo_code: Optional[str] = None
    promo_codes: Optional[list[str]] = None


class MobileSpectatorQuoteRequest(BaseModel):
    payment_type: Literal["spectator"] = "spectator"
    spectator_single_day_passes: int = Field(default=0, ge=0, le=50)
    spectator_weekend_passes: int = Field(default=0, ge=0, le=50)


class MobileRegistrationStartRequest(MobileRegistrationQuoteRequest):
    pass


class MobileSpectatorStartRequest(BaseModel):
    payment_type: Literal["spectator"] = "spectator"
    purchaser_name: str = Field(min_length=1, max_length=120)
    purchaser_phone: str = Field(min_length=1, max_length=32)
    purchaser_email: EmailStr
    purchaser_zip: Optional[str] = None
    spectator_single_day_passes: int = Field(default=0, ge=0, le=50)
    spectator_weekend_passes: int = Field(default=0, ge=0, le=50)
    event_id: Optional[str] = None


class MobileQuoteRequest(BaseModel):
    payment_type: str
    event_id: Optional[str] = None
    class_entries: Optional[list[MobileCheckoutClassEntry]] = None
    purchase_ihra_membership: bool = False
    spectator_single_day_passes: int = Field(default=0, ge=0, le=50)
    spectator_weekend_passes: int = Field(default=0, ge=0, le=50)
    promo_code: Optional[str] = None
    promo_codes: Optional[list[str]] = None


class PricingLineItem(BaseModel):
    type: str
    label: str
    amount: float
    quantity: Optional[int] = None
    unit_price: Optional[float] = None
    class_key: Optional[str] = None


class MobilePricingResponse(BaseModel):
    line_items: list[dict]
    subtotal: float
    discount_amount: float
    total_amount: float
    promo_code: Optional[str] = None
    promo_codes: list[str] = Field(default_factory=list)
    promo_error: Optional[str] = None
    promo_valid: Optional[bool] = None
    spectator_single_day_price: Optional[float] = None
    spectator_weekend_price: Optional[float] = None
    currency: str = "USD"


class MobileStartResponse(BaseModel):
    payment_id: str
    paypal_order_id: str
    approval_url: str = ""
    client_id: str
    environment: str
    status: str
    expires_at: Optional[str] = None
    pricing: MobilePricingResponse
    free_checkout: bool = False
    success: bool = False
    completed: bool = False
    result: Optional[dict[str, Any]] = None
    existing_checkout: bool = False


class MobileApproveResponse(BaseModel):
    status: str
    result: Optional[dict[str, Any]] = None
    error: Optional[str] = None
    paypal_order_id: Optional[str] = None


class MobileStatusResponse(BaseModel):
    payment_id: str
    paypal_order_id: str
    payment_type: Optional[str] = None
    status: str
    expires_at: Optional[str] = None
    is_expired: bool = False
    result: Optional[dict[str, Any]] = None
