"""Transfer an event registration from one racer to another (admin)."""

from __future__ import annotations

from core.models.event import Event
from core.models.racer import Racer
from core.models.registration import EventRegistration
from core.services.racer_pwc_resolver import resolve_racer_pwc_identifier


def transfer_event_registration(
    reg: EventRegistration,
    *,
    target_racer_id: str,
    pwc_id: str,
    event_id: str | None = None,
    class_key: str | None = None,
) -> EventRegistration:
    """
    Reassign a registration to a different racer.

    Payment, QR code, losses, and paid status are preserved on the registration
    document. The linked PayPal checkout is not modified.
    """
    target_racer = Racer.objects(id=target_racer_id).first()
    if not target_racer:
        raise ValueError("Racer not found")

    target_event = reg.event
    if event_id is not None:
        ev = Event.objects(id=event_id).first()
        if not ev:
            raise ValueError("Event not found")
        target_event = ev

    target_class_key = class_key if class_key is not None else reg.class_key
    event_class = next(
        (
            c
            for c in target_event.classes
            if c.key == target_class_key and getattr(c, "is_active", True)
        ),
        None,
    )
    if not event_class:
        raise ValueError("Invalid or inactive class for the selected event")

    dup = EventRegistration.objects(
        event=target_event,
        racer=target_racer,
        class_key=target_class_key,
        id__ne=reg.id,
    ).first()
    if dup:
        raise ValueError(
            "Target racer already has a registration for this class in that event"
        )

    try:
        pwc_identifier = resolve_racer_pwc_identifier(target_racer, pwc_id)
    except ValueError:
        raise

    reg.racer = target_racer
    reg.event = target_event
    reg.class_key = event_class.key
    reg.class_name = event_class.name
    reg.price = float(event_class.price)
    reg.pwc_identifier = pwc_identifier
    reg.save()
    return reg
