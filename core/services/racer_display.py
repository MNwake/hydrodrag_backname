"""Display names for racers in API responses (mobile brackets, etc.)."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from core.models.racer import Racer


def racer_name_parts(racer: "Racer | None") -> tuple[str | None, str | None]:
    """
    First/last name fields for clients that build displayName from those two
  columns (e.g. mobile bracket RegistrationRefBase).
    """
    if racer is None:
        return None, None

    first = (getattr(racer, "first_name", None) or "").strip()
    last = (getattr(racer, "last_name", None) or "").strip()
    if first or last:
        return first or None, last or None

    org = (getattr(racer, "organization", None) or "").strip()
    if org:
        return org, None

    email = (getattr(racer, "email", None) or "").strip()
    if email:
        local = email.split("@", 1)[0].replace(".", " ").replace("_", " ").strip()
        return (local.title() if local else email), None

    return None, None
