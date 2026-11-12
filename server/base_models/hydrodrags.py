# server/base_models/hydrodrags.py
from datetime import datetime

from pydantic import BaseModel, Field
from typing import List, Optional

from server.base_models import MongoReadModel


# -------------------------
# Embedded
# -------------------------

class SponsorBase(BaseModel):
    name: str
    logo_url: Optional[str] = None
    website_url: Optional[str] = None
    is_active: bool = True


class SocialLinkBase(BaseModel):
    platform: str
    url: str


class SpanishContentBase(BaseModel):
    about: Optional[str] = None
    tagline: Optional[str] = None


class NewsItemBase(BaseModel):
    title: str
    description: Optional[str] = None
    media_url: Optional[str] = None
    is_active: bool = True

class WaiverBase(BaseModel):
    title: str
    version: str
    version_number: int = 1
    effective_date: Optional[datetime] = None
    content: str
    is_active: bool = True


class PromoCodeBase(BaseModel):
    code: str
    type: str  # "single_class" | "all_classes" | "ihra_membership"
    is_active: bool = True


class RuleItemBase(BaseModel):
    title: str
    description: str


class RuleCategoryBase(BaseModel):
    category: str
    rules: List[RuleItemBase] = Field(default_factory=list)



# -------------------------
# Create / Update Models
# -------------------------

class SponsorCreate(BaseModel):
    name: str
    logo_url: str
    website_url: Optional[str] = None
    is_active: bool = True


class SponsorUpdate(BaseModel):
    name: Optional[str] = None
    logo_url: Optional[str] = None
    website_url: Optional[str] = None
    is_active: Optional[bool] = None


class NewsItemCreate(BaseModel):
    title: str
    description: Optional[str] = None
    media_url: Optional[str] = None
    is_active: bool = True


class NewsItemUpdate(BaseModel):
    title: Optional[str] = None
    description: Optional[str] = None
    media_url: Optional[str] = None
    is_active: Optional[bool] = None


class PromoCodeCreate(BaseModel):
    code: str
    type: str  # "single_class" | "all_classes" | "ihra_membership"
    is_active: bool = True


class PromoCodeUpdate(BaseModel):
    code: Optional[str] = None
    type: Optional[str] = None
    is_active: Optional[bool] = None

class AssetUpdateResponse(BaseModel):
    field: str
    url: Optional[str]

class WaiverUpdateSchema(BaseModel):
    title: Optional[str] = None
    version: Optional[str] = None
    effective_date: Optional[datetime] = None
    content: Optional[str] = None
    is_active: Optional[bool] = None


# -------------------------
# Main config update
# -------------------------

class HydroDragsConfigUpdate(BaseModel):
    # Branding
    headline: Optional[str] = None
    about: Optional[str] = None
    tagline: Optional[str] = None
    es: Optional[SpanishContentBase] = None
    rules: Optional[List[RuleCategoryBase]] = None

    # Contact
    email: Optional[str] = None
    phone: Optional[str] = None
    support_email: Optional[str] = None
    website_url: Optional[str] = None

    # Pricing
    ihra_membership_price: Optional[float] = None
    spectator_single_day_price: Optional[float] = None
    spectator_weekend_price: Optional[float] = None

    # Promo Codes
    promo_codes: Optional[List[PromoCodeBase]] = None

    # Flags
    is_active: Optional[bool] = None


# ==========================================================
# Main config read model
# ==========================================================

class HydroDragsConfigBase(MongoReadModel):
    # -------- Branding / About --------
    headline: str
    about: Optional[str] = None
    tagline: Optional[str] = None
    es: Optional[SpanishContentBase] = None
    news: List[NewsItemBase] = []
    logo_url: Optional[str] = None
    banner_url: Optional[str] = None
    waiver: Optional[WaiverBase] = None
    rules: Optional[List[RuleCategoryBase]] = None

    # -------- Contact --------
    email: Optional[str] = None
    phone: Optional[str] = None
    support_email: Optional[str] = None
    website_url: Optional[str] = None

    # -------- Pricing --------
    ihra_membership_price: float
    spectator_single_day_price: float
    spectator_weekend_price: float

    # -------- Promo Codes --------
    promo_codes: List[PromoCodeBase] = []

    # -------- Sponsors / Media --------
    sponsors: List[SponsorBase] = []
    media_partners: List[SponsorBase] = []

    # -------- Social --------
    social_links: List[SocialLinkBase] = []

    # -------- Flags --------
    is_active: bool