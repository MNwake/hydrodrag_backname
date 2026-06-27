"""Resolve a racer's PWC selection from profile strings or PWC documents."""

from __future__ import annotations

import re

from core.models.pwc import PWC
from core.models.racer import Racer

_OBJECT_ID_RE = re.compile(r"^[0-9a-fA-F]{24}$")


def racer_profile_pwc_ids(racer: Racer) -> list[str]:
    return [str(s).strip() for s in (racer.pwc_id or []) if str(s).strip()]


def _looks_like_object_id(value: str) -> bool:
    return bool(_OBJECT_ID_RE.match(value))


def resolve_racer_pwc_identifier(racer: Racer, value: str) -> str:
    """
    Return the identifier stored on EventRegistration.pwc_identifier.

    Accepts a string from racer.pwc_id (e.g. "187", "2019 Seadoo Rxpx 300")
    or a PWC document id from the pwcs collection.
    """
    v = (value or "").strip()
    if not v:
        raise ValueError("PWC is required")

    profile = racer_profile_pwc_ids(racer)
    if v in profile:
        return v

    if _looks_like_object_id(v):
        pwc = PWC.objects(id=v, racer=racer).first()
        if pwc:
            return str(pwc.id)

    raise ValueError("PWC not found for this racer")
