"""Admin deletion of event registrations with bracket/speed cleanup."""

from __future__ import annotations

import logging

from core.controllers.round_controller import TournamentService
from core.controllers.speed_session_controller import SpeedSessionController
from core.models.registration import EventRegistration
from core.models.round import Round
from utils import utcnow

logger = logging.getLogger(__name__)


def _ref_id(ref) -> str | None:
    if ref is None:
        return None
    return str(ref.id)


def detach_registration_from_brackets(reg: EventRegistration) -> None:
    """Remove a registration from bracket matchups in its event/class."""
    reg_id = str(reg.id)

    for round_obj in Round.objects(event=reg.event, class_key=reg.class_key):
        changed = False
        new_matchups = []

        for matchup in list(round_obj.matchups or []):
            if _ref_id(matchup.racer_a) == reg_id:
                changed = True
                continue

            if _ref_id(matchup.racer_b) == reg_id:
                matchup.racer_b = None
                matchup.is_bye = False
                changed = True

            if _ref_id(matchup.winner) == reg_id:
                matchup.winner = None
                changed = True

            new_matchups.append(matchup)

        if changed:
            round_obj.matchups = new_matchups
            round_obj.updated_at = utcnow()
            round_obj.save()


async def delete_event_registration(reg: EventRegistration) -> None:
    event = reg.event
    class_key = reg.class_key

    detach_registration_from_brackets(reg)
    reg.delete()

    speed_ctrl = SpeedSessionController(event=event, class_key=class_key)
    if speed_ctrl.session:
        speed_ctrl._rebuild_rankings()
        try:
            await speed_ctrl._broadcast()
        except Exception:
            logger.exception(
                "Speed session broadcast failed after registration delete (class=%s)",
                class_key,
            )

    try:
        await TournamentService.broadcast_brackets(event=event, class_key=class_key)
    except Exception:
        logger.exception(
            "Bracket broadcast failed after registration delete (class=%s)",
            class_key,
        )
