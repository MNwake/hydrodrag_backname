from __future__ import annotations

from collections import defaultdict
from datetime import datetime

from core.models.event import Event
from core.models.event_result import EventResult
from core.models.registration import EventRegistration
from core.models.round import Round
from core.models.speed_session import SpeedSession


def _stored_ref_id(owner, field: str) -> str | None:
    """Read a reference id without loading the target document.

    Dereferencing ``matchup.winner`` raises DoesNotExist when the registration
    was deleted and the matchup still points at it.
    """
    raw = getattr(owner, "_data", {}).get(field)
    if raw is None:
        return None
    ref_id = getattr(raw, "id", None)
    if ref_id is None:
        ref_id = raw
    return str(ref_id)


def _matchup_loser_id(matchup, winner_id: str) -> str | None:
    racer_b_id = _stored_ref_id(matchup, "racer_b")
    if not racer_b_id:
        return None
    racer_a_id = _stored_ref_id(matchup, "racer_a")
    if racer_a_id and racer_a_id != winner_id:
        return racer_a_id
    if racer_b_id != winner_id:
        return racer_b_id
    return None


def _bracket_rank_key(
    reg: EventRegistration,
    *,
    win_counts: dict[str, int],
    loss_counts: dict[str, int],
    last_loss_round: dict[str, int],
) -> tuple:
    reg_id = str(reg.id)
    wins = int(win_counts.get(reg_id, 0))
    losses = int(loss_counts.get(reg_id, int(reg.losses or 0)))
    elim_round = int(last_loss_round.get(reg_id, 0))
    elim_at: datetime | None = reg.eliminated_at
    elim_ts = elim_at.timestamp() if elim_at is not None else 0.0
    # Most wins first; fewer losses next; eliminated later ranks higher.
    return (-wins, losses, -elim_round, -elim_ts, reg.created_at)


def _racer_ref(registration: EventRegistration):
    """Return racer DBRef/id without forcing a full document load."""
    racer = registration._data.get("racer")
    if racer is not None:
        return racer
    try:
        return registration.racer
    except Exception:
        return None


def _upsert_result(
    *,
    event: Event,
    registration: EventRegistration,
    placement: int,
    wins: int,
    losses: int,
    rounds_completed: int,
    top_speed: float = 0,
) -> None:
    racer_ref = _racer_ref(registration)
    if racer_ref is None:
        return

    EventResult.objects(
        event=event,
        racer=racer_ref,
        class_key=registration.class_key,
    ).update_one(
        upsert=True,
        set__event=event,
        set__racer=racer_ref,
        set__class_key=registration.class_key,
        set__class_name=registration.class_name,
        set__pwc_identifier=registration.pwc_identifier,
        set__placement=placement,
        set__wins=wins,
        set__losses=losses,
        set__rounds_completed=rounds_completed,
        set__top_speed=top_speed,
        set__format=event.format,
        set__finalized_at=event.updated_at,
    )


def rebuild_event_results(event: Event) -> int:
    EventResult.objects(event=event).delete()
    created = 0

    if event.format == "top_speed":
        sessions = SpeedSession.objects(event=event)
        by_class_rankings = {s.class_key: s.rankings or [] for s in sessions}
        regs = EventRegistration.objects(event=event)
        by_class_regs: dict[str, list[EventRegistration]] = defaultdict(list)
        for reg in regs:
            by_class_regs[reg.class_key].append(reg)

        for class_key, class_regs in by_class_regs.items():
            rankings = by_class_rankings.get(class_key, [])
            ranking_map = {str(r.registration_id): r.place for r in rankings}
            speed_map = {str(r.registration_id): float(r.top_speed or 0) for r in rankings}
            sorted_regs = sorted(
                class_regs,
                key=lambda r: ranking_map.get(str(r.id), 10_000),
            )
            for index, reg in enumerate(sorted_regs, start=1):
                reg_id = str(reg.id)
                placement = ranking_map.get(reg_id, index)
                top_speed = speed_map.get(reg_id, float(reg.top_speed or 0))
                _upsert_result(
                    event=event,
                    registration=reg,
                    placement=placement,
                    wins=0,
                    losses=0,
                    rounds_completed=0,
                    top_speed=top_speed,
                )
                created += 1
        return created

    regs = list(EventRegistration.objects(event=event))
    win_counts: dict[str, int] = defaultdict(int)
    loss_counts: dict[str, int] = defaultdict(int)
    rounds_completed: dict[str, int] = defaultdict(int)
    last_loss_round: dict[str, int] = defaultdict(int)
    for round_doc in Round.objects(event=event):
        round_number = int(round_doc.round_number or 0)
        for matchup in round_doc.matchups or []:
            winner_id = _stored_ref_id(matchup, "winner")
            if not winner_id:
                continue
            win_counts[winner_id] += 1
            rounds_completed[winner_id] += 1
            loser_id = _matchup_loser_id(matchup, winner_id)
            if loser_id:
                loss_counts[loser_id] += 1
                rounds_completed[loser_id] += 1
                last_loss_round[loser_id] = max(last_loss_round[loser_id], round_number)
    by_class: dict[str, list[EventRegistration]] = defaultdict(list)
    for reg in regs:
        by_class[reg.class_key].append(reg)

    for class_regs in by_class.values():
        sorted_regs = sorted(
            class_regs,
            key=lambda reg: _bracket_rank_key(
                reg,
                win_counts=win_counts,
                loss_counts=loss_counts,
                last_loss_round=last_loss_round,
            ),
        )
        for placement, reg in enumerate(sorted_regs, start=1):
            reg_id = str(reg.id)
            wins = int(win_counts.get(reg_id, 0))
            losses = int(loss_counts.get(reg_id, int(reg.losses or 0)))
            _upsert_result(
                event=event,
                registration=reg,
                placement=placement,
                wins=wins,
                losses=losses,
                rounds_completed=int(rounds_completed.get(reg_id, wins + losses)),
            )
            created += 1
    return created


def rebuild_event_results_if_missing(event: Event) -> bool:
    if EventResult.objects(event=event).first():
        return False
    rebuild_event_results(event)
    return True
