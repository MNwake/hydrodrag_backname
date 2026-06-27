from datetime import datetime, timezone

from mongoengine import (
    StringField,
    FloatField,
    BooleanField,
    IntField,
    ListField,
    EmbeddedDocument,
    EmbeddedDocumentField, DateTimeField,
)
from core.models import BaseDocument


# -------------------------
# Embedded documents
# -------------------------


class PromoCode(EmbeddedDocument):
    code = StringField(required=True)  # "RACER29"
    type = StringField(
        required=True,
        choices=["single_class", "all_classes"],
    )
    is_active = BooleanField(default=True)

class Sponsor(EmbeddedDocument):
    name = StringField(required=True)
    logo_url = StringField()
    website_url = StringField()
    is_active = BooleanField(default=True)

class SocialLink(EmbeddedDocument):
    platform = StringField(required=True)  # "instagram", "facebook", etc
    url = StringField(required=True)


class SpanishContent(EmbeddedDocument):
    about = StringField()
    tagline = StringField()


class NewsItem(EmbeddedDocument):
    title = StringField(required=True)
    description = StringField()
    media_url = StringField()  # image OR video (admin decides)
    is_active = BooleanField(default=True)


class WaiverConfig(EmbeddedDocument):
    title = StringField(default="HydroDrag Waiver")
    version = StringField(required=True, default="2026")
    version_number = IntField(default=1)
    effective_date = DateTimeField(default=lambda: datetime.now(timezone.utc))
    content = StringField(required=True)
    is_active = BooleanField(default=True)


class RuleItem(EmbeddedDocument):
    title = StringField(required=True)
    description = StringField(required=True)

    @classmethod
    def from_payload(cls, data: dict) -> "RuleItem":
        return cls(**data)


class RuleCategory(EmbeddedDocument):
    category = StringField(required=True)  # e.g. "Safety", "Equipment"
    rules = ListField(EmbeddedDocumentField(RuleItem))

    @classmethod
    def from_payload(cls, data: dict) -> "RuleCategory":
        if "rules" in data and data["rules"] is not None:
            data["rules"] = [RuleItem.from_payload(r) for r in data["rules"]]
        return cls(**data)


# -------------------------
# Main config document
# -------------------------

class HydroDragsConfig(BaseDocument):
    """
    Singleton document holding HydroDrags company-wide configuration.
    """

    # -------- Branding / About --------
    headline = StringField(default="HydroDrags")
    about = StringField()
    tagline = StringField()

    logo_url = StringField()
    banner_url = StringField()

    es = EmbeddedDocumentField(SpanishContent)

    news = ListField(EmbeddedDocumentField(NewsItem))
    waiver = EmbeddedDocumentField(WaiverConfig)
    rules = ListField(EmbeddedDocumentField(RuleCategory))

    # -------- Contact --------
    email = StringField()
    phone = StringField()
    support_email = StringField()
    website_url = StringField()

    # -------- Pricing (GLOBAL) --------
    ihra_membership_price = FloatField(default=85.00)
    spectator_single_day_price = FloatField(default=0.00)
    spectator_weekend_price = FloatField(default=35.00)
    promo_codes = ListField(EmbeddedDocumentField(PromoCode))

    # -------- Sponsors --------
    sponsors = ListField(EmbeddedDocumentField(Sponsor))
    media_partners = ListField(EmbeddedDocumentField(Sponsor))

    # -------- Social --------
    social_links = ListField(EmbeddedDocumentField(SocialLink))

    # -------- Flags --------
    is_active = BooleanField(default=True)

    meta = {
        "collection": "hydrodrags_config",
    }

    @classmethod
    def get(cls) -> "HydroDragsConfig":
        """
        Always return the single active config.
        Creates one if missing.
        """
        config = cls.objects(is_active=True).first()
        if not config:
            config = cls().save()
        return config