"""Attendee category rules for SpectatorTicket (mobile vs admin)."""

from __future__ import annotations

DEFAULT_ATTENDEE_CATEGORY = "spectator"
ADMIN_ONLY_ATTENDEE_CATEGORIES = frozenset({"vendor", "sponsor", "vip"})
ALL_ATTENDEE_CATEGORIES = frozenset(
    {DEFAULT_ATTENDEE_CATEGORY, *ADMIN_ONLY_ATTENDEE_CATEGORIES}
)


def category_for_mobile_ticket() -> str:
    """Mobile and PayPal flows always create spectator tickets."""
    return DEFAULT_ATTENDEE_CATEGORY


def normalize_admin_attendee_category(value: str | None) -> str:
    """
    Validate category for admin-created tickets only.
    Non-spectator categories cannot be set from mobile routes.
    """
    if not value or not str(value).strip():
        return DEFAULT_ATTENDEE_CATEGORY
    normalized = str(value).strip().lower()
    if normalized not in ALL_ATTENDEE_CATEGORIES:
        raise ValueError(
            f"Invalid attendee_category '{value}'. "
            f"Allowed: {', '.join(sorted(ALL_ATTENDEE_CATEGORIES))}"
        )
    return normalized


def read_attendee_category(document) -> str:
    """Existing DB rows without the field are treated as spectator."""
    raw = getattr(document, "attendee_category", None)
    if not raw:
        return DEFAULT_ATTENDEE_CATEGORY
    return str(raw).lower()
