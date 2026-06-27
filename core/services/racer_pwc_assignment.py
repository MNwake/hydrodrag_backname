"""Assign a PWC identifier to a racer profile and event registrations."""

from __future__ import annotations

from core.models.event import Event
from core.models.racer import Racer
from core.models.registration import EventRegistration
from core.services.racer_pwc_resolver import racer_profile_pwc_ids


def ensure_racer_profile_pwc(racer: Racer, value: str) -> None:
    """Append [value] to racer.pwc_id when not already on the profile."""
    v = (value or "").strip()
    if not v:
        raise ValueError("PWC identifier cannot be empty")

    profile = racer_profile_pwc_ids(racer)
    if v in profile:
        return

    racer.pwc_id = profile + [v]
    racer.save()


def sync_event_registrations_pwc(racer: Racer, event: Event, pwc_identifier: str) -> int:
    """Set pwc_identifier on every registration for this racer at this event."""
    v = (pwc_identifier or "").strip()
    if not v:
        raise ValueError("PWC identifier cannot be empty")

    return EventRegistration.objects(event=event, racer=racer).update(set__pwc_identifier=v)


def assign_racer_pwc_for_event(racer: Racer, event: Event, value: str) -> str:
    """
    Store a PWC number/string on the racer profile and apply it to all
    of their registrations for the given event.
    """
    v = (value or "").strip()
    if not v:
        raise ValueError("PWC identifier cannot be empty")

    ensure_racer_profile_pwc(racer, v)
    sync_event_registrations_pwc(racer, event, v)
    return v
