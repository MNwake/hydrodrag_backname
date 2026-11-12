import logging
import random
import uuid
from typing import Optional

from core.controllers.score_broadcaster import ScoreBroadcaster
from core.models.round import Round, Matchup
from core.models.event import Event
from core.models.registration import EventRegistration
from server.base_models.round import BracketsBase
from utils import utcnow

logger = logging.getLogger("hydrodrags.brackets")

BRACKET_ORDER = {"W": 0, "L": 1, "C": 2}


# ------------------------------------------------------------------
# Helpers
# ------------------------------------------------------------------

def _build_winner_round(seeded: list[tuple[int, EventRegistration]]) -> list[Matchup]:
    matchups: list[Matchup] = []
    left = 0
    right = len(seeded) - 1

    while left < right:
        seed_a, racer_a = seeded[left]
        seed_b, racer_b = seeded[right]
        matchups.append(
            Matchup(
                racer_a=racer_a,
                racer_b=racer_b,
                bracket="W",
                seed_a=seed_a,
                seed_b=seed_b,
            )
        )
        left += 1
        right -= 1

    if left == right:
        seed, racer = seeded[left]
        matchups.append(
            Matchup(
                racer_a=racer,
                racer_b=None,
                bracket="W",
                seed_a=seed,
                seed_b=None,
                is_bye=True,
            )
        )

    return matchups


def _last_round_played(event: Event, class_key: str, reg: EventRegistration) -> int:
    reg_id = str(reg.id)
    last = 0
    for r in Round.objects(event=event, class_key=class_key).only("round_number", "matchups"):
        for m in r.matchups:
            if not m.racer_a:
                continue
            a_id = str(m.racer_a.id)
            b_id = str(m.racer_b.id) if m.racer_b else None
            if a_id == reg_id or (b_id and b_id == reg_id):
                last = max(last, r.round_number)
    return last


def _bye_count(event: Event, class_key: str, reg: EventRegistration, bracket: str) -> int:
    """Lifetime byes / solo walkovers for this racer in one bracket column."""
    reg_id = str(reg.id)
    count = 0
    for r in Round.objects(event=event, class_key=class_key).only("matchups"):
        for m in r.matchups:
            if m.bracket != bracket:
                continue
            if not m.racer_a or m.racer_b is not None:
                continue
            if str(m.racer_a.id) != reg_id:
                continue
            if getattr(m, "is_bye", False):
                count += 1
            elif m.winner is not None and str(m.winner.id) == reg_id:
                # Legacy or completed walkover rows without is_bye persisted
                count += 1
    return count


LaneCounts = dict[str, tuple[int, int]]


def _lane_counts_from_matchups(matchups) -> LaneCounts:
    """(lane 1, lane 2) runs per registration id; racer_a is lane 1, racer_b is lane 2."""
    counts: dict[str, list[int]] = {}
    for m in matchups:
        if m.winner is None or m.racer_a is None or m.racer_b is None:
            continue
        counts.setdefault(str(m.racer_a.id), [0, 0])[0] += 1
        counts.setdefault(str(m.racer_b.id), [0, 0])[1] += 1
    return {rid: (c[0], c[1]) for rid, c in counts.items()}


def _lane_counts(*, event: Event, class_key: str) -> LaneCounts:
    rounds = Round.objects(event=event, class_key=class_key).only("matchups")
    return _lane_counts_from_matchups(m for r in rounds for m in r.matchups)


def _lane_balance(counts: LaneCounts, reg: EventRegistration) -> int:
    lane_1, lane_2 = counts.get(str(reg.id), (0, 0))
    return lane_1 - lane_2


def _order_lanes(
    a: EventRegistration,
    b: EventRegistration,
    *,
    counts: LaneCounts,
    existing: Optional[Matchup] = None,
) -> tuple[EventRegistration, EventRegistration]:
    """
    Return (lane 1, lane 2). The racer with more lane-1 runs (net of lane 2) takes lane 2.
    Ties keep an existing row's order for the same pair so rebuilds don't flip lanes.
    """
    same_pair = (
        existing is not None
        and existing.racer_a is not None
        and existing.racer_b is not None
        and {str(existing.racer_a.id), str(existing.racer_b.id)} == {str(a.id), str(b.id)}
    )
    existing_order = (a, b)
    if same_pair and str(existing.racer_a.id) != str(a.id):
        existing_order = (b, a)

    if same_pair and existing.winner is not None:
        return existing_order

    bal_a = _lane_balance(counts, a)
    bal_b = _lane_balance(counts, b)
    if bal_a > bal_b:
        return b, a
    if bal_a < bal_b:
        return a, b
    if same_pair:
        return existing_order
    return (a, b) if random.random() < 0.5 else (b, a)


def _bye_count_for_fairness(event: Event, class_key: str, reg: EventRegistration) -> int:
    """True byes across W and L — rotate byes so W-bye recipients are deprioritized in L."""
    return _bye_count(event, class_key, reg, "W") + _bye_count(event, class_key, reg, "L")


def _pick_bye_recipient(
    *, event: Event, class_key: str, regs: list[EventRegistration]
) -> EventRegistration:
    """
    Who receives the solo bye. Prefer the natural (last feeder) slot only if they
    have never had a bye; otherwise pick another eligible racer.
    """
    if not regs:
        raise ValueError("Cannot pick bye recipient from empty list")

    natural = regs[-1]
    if _bye_count_for_fairness(event, class_key, natural) == 0:
        return natural

    eligible = [r for r in regs if _bye_count_for_fairness(event, class_key, r) == 0]
    pool = eligible if eligible else list(regs)

    scored = []
    for r in pool:
        scored.append(
            (
                _bye_count_for_fairness(event, class_key, r),
                -_last_round_played(event, class_key, r),
                random.random(),
                r,
            )
        )
    scored.sort()
    return scored[0][3]


def _order_regs_for_bye_slot(
    *, event: Event, class_key: str, regs: list[EventRegistration], bracket: str
) -> list[EventRegistration]:
    """Pair from the front; bye recipient is last (after [_pick_bye_recipient])."""
    if len(regs) % 2 == 0 or not regs:
        return regs
    recipient = _pick_bye_recipient(event=event, class_key=class_key, regs=regs)
    rest = [r for r in regs if r.id != recipient.id]
    return rest + [recipient]


def _advancers_in_feeder_order(
    prev_matchups: list[Matchup], *, l_advancers_only: bool = False
) -> list[EventRegistration]:
    """Advancers in prior-round matchup order (last entry = last feeder / alignment slot)."""
    advancers: list[EventRegistration] = []
    for m in prev_matchups:
        adv = _advancer_from_matchup(m)
        if adv is None:
            continue
        if l_advancers_only and adv.losses != 1:
            continue
        advancers.append(adv)
    return advancers


def _advancer_from_matchup(m: Matchup) -> Optional[EventRegistration]:
    if m.winner is not None:
        return m.winner
    if m.racer_b is None and m.racer_a is not None and getattr(m, "is_bye", False):
        return m.racer_a
    return None


def _winners_from_prev_matchups(prev_matchups: list[Matchup]) -> list[EventRegistration]:
    advancers: list[EventRegistration] = []
    for m in prev_matchups:
        adv = _advancer_from_matchup(m)
        if adv is not None:
            advancers.append(adv)
    return advancers


def _bracket_matchups_decided(matchups: list[Matchup]) -> bool:
    if not matchups:
        return False
    for m in matchups:
        if _advancer_from_matchup(m) is None:
            return False
    return True


def _should_advance_column(prev_matchups: list[Matchup], *, bracket: str) -> bool:
    """True when at least one prior heat has produced an advancer for this column."""
    advancers = _winners_from_prev_matchups(prev_matchups)
    if bracket == "L":
        advancers = [a for a in advancers if a.losses == 1]
    return len(advancers) >= 1


def _last_wl_round_number(*, event: Event, class_key: str) -> int:
    last_wl = 0
    for r in Round.objects(event=event, class_key=class_key).order_by("round_number"):
        if any(m.bracket in ("W", "L") for m in r.matchups):
            last_wl = max(last_wl, r.round_number)
    return last_wl


def _last_championship_round_number(*, event: Event, class_key: str) -> int:
    last_c = 0
    for r in Round.objects(event=event, class_key=class_key).order_by("round_number"):
        if any(m.bracket == "C" for m in r.matchups):
            last_c = max(last_c, r.round_number)
    return last_c


def _has_completed_championship(*, event: Event, class_key: str) -> bool:
    for r in Round.objects(event=event, class_key=class_key).only("matchups"):
        for m in r.matchups:
            if m.bracket == "C" and m.winner is not None:
                return True
    return False


def _championship_target_round_number(*, event: Event, class_key: str, mode: str) -> int:
    last_wl = _last_wl_round_number(event=event, class_key=class_key)
    last_c = _last_championship_round_number(event=event, class_key=class_key)
    if mode == "championship_rematch":
        return (last_c + 1) if last_c else (last_wl + 1 if last_wl else 1)
    return max(last_wl + 1, 1)


def _finals_state(*, event: Event, class_key: str) -> Optional[str]:
    racers = list(EventRegistration.objects(event=event, class_key=class_key, losses__lt=2))
    undefeated = [r for r in racers if r.losses == 0]
    one_loss = [r for r in racers if r.losses == 1]

    if len(undefeated) == 1 and len(one_loss) == 1:
        return "championship"
    if len(undefeated) == 0 and len(one_loss) == 2 and _has_completed_championship(
        event=event, class_key=class_key
    ):
        return "championship_rematch"
    return None


def _awaiting_championship_opponent(*, event: Event, class_key: str) -> bool:
    """
    True when the W-side survivor should wait for L (not get a solo W bye round).
    One undefeated remains while the 1-loss finalist is still being decided.
    """
    racers = list(EventRegistration.objects(event=event, class_key=class_key, losses__lt=2))
    undefeated = [r for r in racers if r.losses == 0]
    one_loss = [r for r in racers if r.losses == 1]
    if len(undefeated) != 1:
        return False
    if len(one_loss) == 1:
        return False
    return len(one_loss) > 1


def _should_skip_solo_w_next_round(
    *, event: Event, class_key: str, prev_matchups: list[Matchup]
) -> bool:
    """No next W round when only the undefeated survivor would get a bye row."""
    if not _bracket_matchups_decided(prev_matchups):
        return False
    advancers = _winners_from_prev_matchups(prev_matchups)
    undefeated_adv = [a for a in advancers if a is not None and a.losses == 0]
    if len(undefeated_adv) != 1:
        return False
    racers = list(EventRegistration.objects(event=event, class_key=class_key, losses__lt=2))
    one_loss = [r for r in racers if r.losses == 1]
    if len(one_loss) == 0:
        return True
    return _awaiting_championship_opponent(event=event, class_key=class_key)


def _prune_spurious_w_bye_rounds(*, event: Event, class_key: str) -> None:
    """Remove W-only rounds that are a solo bye for the last undefeated racer."""
    for r in list(Round.objects(event=event, class_key=class_key).order_by("round_number")):
        w, l, c = _split_matchups(list(r.matchups))
        if l or c or len(w) != 1:
            continue
        m = w[0]
        if not m.racer_a or m.racer_a.losses != 0 or m.racer_b is not None:
            continue
        if not getattr(m, "is_bye", False):
            continue
        racers = list(EventRegistration.objects(event=event, class_key=class_key, losses__lt=2))
        undefeated = [x for x in racers if x.losses == 0]
        one_loss = [x for x in racers if x.losses == 1]
        if len(undefeated) != 1:
            continue
        if len(one_loss) >= 1 or len(racers) <= 1:
            r.delete()


def _get_or_create_round(*, event: Event, class_key: str, round_number: int) -> Round:
    existing = Round.objects(event=event, class_key=class_key, round_number=round_number).first()
    if existing:
        return existing
    return Round(
        event=event,
        class_key=class_key,
        round_number=round_number,
        matchups=[],
    ).save()


def _championship_matchup(
    ra: EventRegistration,
    rb: EventRegistration,
    *,
    lane_counts: LaneCounts,
    existing: Optional[Matchup] = None,
) -> Matchup:
    a, b = _order_lanes(ra, rb, counts=lane_counts, existing=existing)
    return Matchup(
        racer_a=a,
        racer_b=b,
        bracket="C",
        seed_a=1,
        seed_b=2,
    )


def _loser_source_w_index(round_obj: Round, reg_id: str) -> tuple[int, str]:
    for idx, m in enumerate(round_obj.matchups):
        if m.bracket != "W" or not m.winner or not m.racer_b:
            continue
        loser = RoundController._get_loser(m)
        if loser and str(loser.id) == reg_id:
            return (idx, reg_id)
    return (10**9, reg_id)


def _split_matchups(matchups: list[Matchup]) -> tuple[list[Matchup], list[Matchup], list[Matchup]]:
    w, l, c = [], [], []
    for m in matchups:
        if m.bracket == "W":
            w.append(m)
        elif m.bracket == "L":
            l.append(m)
        elif m.bracket == "C":
            c.append(m)
    return w, l, c


def _join_matchups(w: list[Matchup], l: list[Matchup], c: list[Matchup]) -> list[Matchup]:
    return w + l + c


def _next_seed(matchups: list[Matchup]) -> int:
    n = 0
    for m in matchups:
        n = max(n, m.seed_a, m.seed_b or 0)
    return n + 1


def _solo_bye_count(matchups: list[Matchup], bracket: str) -> int:
    return sum(
        1
        for m in matchups
        if m.bracket == bracket
        and m.racer_b is None
        and m.racer_a is not None
        and getattr(m, "is_bye", False)
    )


def _racer_ids_in_round(round_obj: Round, brackets: tuple[str, ...] = ("W", "L", "C")) -> set[str]:
    ids: set[str] = set()
    for m in round_obj.matchups:
        if m.bracket not in brackets:
            continue
        if m.racer_a:
            ids.add(str(m.racer_a.id))
        if m.racer_b:
            ids.add(str(m.racer_b.id))
    return ids


def _racer_ids_in_bracket_column(round_obj: Round, bracket: str) -> set[str]:
    """Registration ids already assigned in one W/L/C column (not other columns)."""
    return _racer_ids_in_round(round_obj, (bracket,))


def _feeder_is_true_bye(m: Matchup) -> bool:
    return m.racer_b is None and m.racer_a is not None and getattr(m, "is_bye", False)


def _next_slot_is_bye(
    *,
    event: Event | None = None,
    class_key: str | None = None,
    bracket: str,
    prev_round: Round | None,
    prev_matchups: list[Matchup],
    slot: int,
    racer_a: EventRegistration | None,
    racer_b,
    adv_a,
    adv_b,
    l_advancers_only: bool = False,
) -> bool:
    """Bye vs pending: only the chosen bye recipient; never repeat a prior bye."""
    if racer_b is not None or racer_a is None:
        return False

    idx_a = 2 * slot
    idx_b = 2 * slot + 1
    if adv_a and idx_b < len(prev_matchups):
        if _advancer_from_matchup(prev_matchups[idx_b]) is None:
            return False
    if adv_b and idx_a < len(prev_matchups):
        if _advancer_from_matchup(prev_matchups[idx_a]) is None:
            return False

    if bracket == "L" and prev_round is not None and not _all_w_done_in_round(prev_round):
        return False

    if event is None or not class_key:
        if adv_a:
            return _feeder_is_true_bye(prev_matchups[idx_a])
        if adv_b:
            return _feeder_is_true_bye(prev_matchups[idx_b])
        return False

    advancers = _advancers_in_feeder_order(
        prev_matchups, l_advancers_only=l_advancers_only
    )
    if len(advancers) % 2 == 0:
        return False

    recipient = _pick_bye_recipient(event=event, class_key=class_key, regs=advancers)
    if str(racer_a.id) != str(recipient.id):
        return False
    return _bye_count_for_fairness(event, class_key, racer_a) == 0


def _solo_row_is_bye(
    *,
    event: Event,
    class_key: str,
    bracket: str,
    prev_round: Round | None,
    ordered: list[EventRegistration],
    racer_a: EventRegistration,
    racer_b: Optional[EventRegistration],
) -> bool:
    if racer_b is not None or len(ordered) % 2 == 0:
        return False
    if bracket == "L" and prev_round is not None and not _all_w_done_in_round(prev_round):
        return False
    recipient = _pick_bye_recipient(event=event, class_key=class_key, regs=ordered)
    return (
        str(racer_a.id) == str(recipient.id)
        and _bye_count_for_fairness(event, class_key, racer_a) == 0
    )


def _append_slot_matchup(
    *,
    result: list[Matchup],
    existing: list[Matchup],
    slot: int,
    racer_a: EventRegistration,
    racer_b: Optional[EventRegistration],
    bracket: str,
    seed_i: int,
    slot_is_bye: bool,
    lane_counts: Optional[LaneCounts] = None,
) -> int:
    existing_m = existing[slot] if slot < len(existing) else None
    if racer_b is not None and lane_counts is not None:
        racer_a, racer_b = _order_lanes(
            racer_a, racer_b, counts=lane_counts, existing=existing_m
        )
    if existing_m:
        existing_m.racer_a = racer_a
        existing_m.racer_b = racer_b
        existing_m.is_bye = slot_is_bye
        if existing_m.winner:
            valid_ids = {
                str(x.id) for x in (existing_m.racer_a, existing_m.racer_b) if x is not None
            }
            if str(existing_m.winner.id) not in valid_ids:
                existing_m.winner = None
        result.append(existing_m)
    else:
        result.append(
            Matchup(
                racer_a=racer_a,
                racer_b=racer_b,
                bracket=bracket,
                seed_a=seed_i,
                seed_b=seed_i + 1 if racer_b else None,
                is_bye=slot_is_bye,
            )
        )
    return seed_i + 2


def _build_slots_from_ordered_advancers(
    *,
    event: Event,
    class_key: str,
    ordered: list[EventRegistration],
    existing: list[Matchup],
    bracket: str,
    prev_round: Round | None,
    prev_matchup_count: int,
    lane_counts: Optional[LaneCounts] = None,
) -> list[Matchup]:
    """
    Pair advancers in list order into the same number of slots as the prior round.
    Odd count: bye recipient is last in [ordered] (from [_pick_bye_recipient]).
    """
    slot_count = (prev_matchup_count + 1) // 2
    result: list[Matchup] = []
    seed_i = 1
    pos = 0
    for slot in range(slot_count):
        if pos >= len(ordered):
            break
        racer_a = ordered[pos]
        pos += 1
        racer_b = ordered[pos] if pos < len(ordered) else None
        if racer_b is not None:
            pos += 1
        slot_is_bye = _solo_row_is_bye(
            event=event,
            class_key=class_key,
            bracket=bracket,
            prev_round=prev_round,
            ordered=ordered,
            racer_a=racer_a,
            racer_b=racer_b,
        )
        seed_i = _append_slot_matchup(
            result=result,
            existing=existing,
            slot=slot,
            racer_a=racer_a,
            racer_b=racer_b,
            bracket=bracket,
            seed_i=seed_i,
            slot_is_bye=slot_is_bye,
            lane_counts=lane_counts,
        )
    return result


def _build_incremental_column(
    *,
    event: Event | None = None,
    class_key: str | None = None,
    prev_round: Round | None = None,
    prev_matchups: list[Matchup],
    existing: list[Matchup],
    bracket: str,
    l_advancers_only: bool = False,
) -> list[Matchup]:
    """Rebuild a bracket column from prior-round feeders (racer_a always set)."""
    if not prev_matchups:
        return []

    lane_counts = (
        _lane_counts(event=event, class_key=class_key)
        if event is not None and class_key
        else None
    )

    # Prior column fully decided: keep feeder alignment only when the natural (last)
    # feeder can take the bye; otherwise reorder so someone without a bye gets it.
    if (
        event is not None
        and class_key
        and _bracket_matchups_decided(prev_matchups)
    ):
        advancers = _advancers_in_feeder_order(
            prev_matchups, l_advancers_only=l_advancers_only
        )
        if advancers and len(advancers) % 2 == 1:
            recipient = _pick_bye_recipient(
                event=event, class_key=class_key, regs=advancers
            )
            natural = advancers[-1]
            if str(recipient.id) != str(natural.id):
                ordered = _order_regs_for_bye_slot(
                    event=event,
                    class_key=class_key,
                    regs=advancers,
                    bracket=bracket,
                )
                return _build_slots_from_ordered_advancers(
                    event=event,
                    class_key=class_key,
                    ordered=ordered,
                    existing=existing,
                    bracket=bracket,
                    prev_round=prev_round,
                    prev_matchup_count=len(prev_matchups),
                    lane_counts=lane_counts,
                )

    slot_count = (len(prev_matchups) + 1) // 2
    result: list[Matchup] = []
    seed_i = 1

    for slot in range(slot_count):
        idx_a = 2 * slot
        idx_b = 2 * slot + 1

        adv_a = _advancer_from_matchup(prev_matchups[idx_a]) if idx_a < len(prev_matchups) else None
        adv_b = (
            _advancer_from_matchup(prev_matchups[idx_b])
            if idx_b < len(prev_matchups)
            else None
        )

        if l_advancers_only:
            if adv_a is not None and adv_a.losses != 1:
                adv_a = None
            if adv_b is not None and adv_b.losses != 1:
                adv_b = None

        if adv_a is None and adv_b is None:
            continue

        if adv_a is not None and adv_b is not None:
            racer_a, racer_b = adv_a, adv_b
        elif adv_a is not None:
            racer_a, racer_b = adv_a, None
        else:
            racer_a, racer_b = adv_b, None

        slot_is_bye = _next_slot_is_bye(
            event=event,
            class_key=class_key,
            bracket=bracket,
            prev_round=prev_round,
            prev_matchups=prev_matchups,
            slot=slot,
            racer_a=racer_a,
            racer_b=racer_b,
            adv_a=adv_a,
            adv_b=adv_b,
            l_advancers_only=l_advancers_only,
        )
        seed_i = _append_slot_matchup(
            result=result,
            existing=existing,
            slot=slot,
            racer_a=racer_a,
            racer_b=racer_b,
            bracket=bracket,
            seed_i=seed_i,
            slot_is_bye=slot_is_bye,
            lane_counts=lane_counts,
        )

    return result


def _sync_next_round_column(
    *,
    event: Event,
    class_key: str,
    prev_round_number: int,
    next_round_number: int,
    bracket: str,
) -> None:
    """Rebuild next-round W or L from prior-round feeders (partial slots as heats finish)."""
    if _tournament_is_complete(event=event, class_key=class_key):
        _clear_next_round_bracket(
            event=event, class_key=class_key, round_number=next_round_number, bracket=bracket
        )
        return

    if _finals_state(event=event, class_key=class_key) and bracket in ("W", "L"):
        _clear_next_round_bracket(
            event=event, class_key=class_key, round_number=next_round_number, bracket=bracket
        )
        return

    prev = Round.objects(event=event, class_key=class_key, round_number=prev_round_number).first()
    if not prev:
        return

    prev_col = [m for m in prev.matchups if m.bracket == bracket]
    if not prev_col:
        return

    if not _should_advance_column(prev_col, bracket=bracket):
        _clear_next_round_bracket(
            event=event, class_key=class_key, round_number=next_round_number, bracket=bracket
        )
        return

    if bracket == "W" and _should_skip_solo_w_next_round(
        event=event, class_key=class_key, prev_matchups=prev_col
    ):
        _clear_next_round_bracket(
            event=event, class_key=class_key, round_number=next_round_number, bracket=bracket
        )
        return

    next_round = Round.objects(
        event=event, class_key=class_key, round_number=next_round_number
    ).first()
    if not next_round:
        next_round = _get_or_create_round(
            event=event, class_key=class_key, round_number=next_round_number
        )

    w, l, c = _split_matchups(list(next_round.matchups))
    existing = w if bracket == "W" else (l if bracket == "L" else c)

    merged = _build_incremental_column(
        event=event,
        class_key=class_key,
        prev_round=prev,
        prev_matchups=prev_col,
        existing=existing,
        bracket=bracket,
        l_advancers_only=(bracket == "L"),
    )
    if not merged:
        _clear_next_round_bracket(
            event=event, class_key=class_key, round_number=next_round_number, bracket=bracket
        )
        return

    if (
        bracket == "W"
        and len(merged) == 1
        and merged[0].racer_b is None
        and merged[0].racer_a
        and merged[0].racer_a.losses == 0
        and getattr(merged[0], "is_bye", False)
        and _should_skip_solo_w_next_round(
            event=event, class_key=class_key, prev_matchups=prev_col
        )
    ):
        _clear_next_round_bracket(
            event=event, class_key=class_key, round_number=next_round_number, bracket=bracket
        )
        return

    if bracket == "W":
        next_round.matchups = _join_matchups(merged, l, c)
    elif bracket == "L":
        next_round.matchups = _join_matchups(w, merged, c)
    else:
        next_round.matchups = _join_matchups(w, l, merged)

    next_round.updated_at = utcnow()
    next_round.save()


def _clear_next_round_bracket(
    *, event: Event, class_key: str, round_number: int, bracket: str
) -> None:
    nxt = Round.objects(event=event, class_key=class_key, round_number=round_number).first()
    if not nxt:
        return
    remaining = [m for m in nxt.matchups if m.bracket != bracket]
    if len(remaining) == len(nxt.matchups):
        return
    if remaining:
        nxt.matchups = remaining
        nxt.updated_at = utcnow()
        nxt.save()
    else:
        nxt.delete()


def _rebuild_losers_for_round(round_obj: Round) -> None:
    """Pair 1-loss racers into L matchups for this round (same round as W losers drop)."""
    event = round_obj.event
    class_key = round_obj.class_key
    w, l_finished, l_open = [], [], []

    for m in round_obj.matchups:
        if m.bracket == "W":
            w.append(m)
        elif m.bracket == "L":
            if m.winner is not None:
                l_finished.append(m)
            else:
                l_open.append(m)

    if not w:
        return

    all_1l = list(EventRegistration.objects(event=event, class_key=class_key, losses=1))
    all_1l_ids = {str(r.id) for r in all_1l}

    def _l_row_valid(m: Matchup) -> bool:
        if not m.racer_a or str(m.racer_a.id) not in all_1l_ids:
            return False
        if m.racer_b is not None and str(m.racer_b.id) not in all_1l_ids:
            return False
        return True

    l_finished = [m for m in l_finished if _l_row_valid(m)]
    finished_winner_ids = {str(m.winner.id) for m in l_finished if m.winner}

    l_open_valid: list[Matchup] = []
    l_open_pending_reuse: list[Matchup] = []
    l_open_solo: list[Matchup] = []
    for m in l_open:
        if not _l_row_valid(m):
            continue
        if m.racer_b is None:
            if getattr(m, "is_bye", False):
                l_open_solo.append(m)
            else:
                # Awaiting opponent — racer re-enters the pairing pool below.
                l_open_pending_reuse.append(m)
        else:
            l_open_valid.append(m)

    in_open = {str(x.id) for m in l_open_valid for x in (m.racer_a, m.racer_b) if x}
    unplaced_ids: set[str] = set()
    unplaced: list[EventRegistration] = []
    for r in all_1l:
        rid = str(r.id)
        if rid in in_open or rid in finished_winner_ids or rid in unplaced_ids:
            continue
        unplaced.append(r)
        unplaced_ids.add(rid)
    for m in l_open_pending_reuse:
        if not m.racer_a:
            continue
        rid = str(m.racer_a.id)
        if rid in in_open or rid in finished_winner_ids or rid in unplaced_ids:
            continue
        unplaced.append(m.racer_a)
        unplaced_ids.add(rid)
    for m in l_open_solo:
        if not m.racer_a:
            continue
        rid = str(m.racer_a.id)
        if rid in unplaced_ids:
            continue
        unplaced.append(m.racer_a)
        unplaced_ids.add(rid)

    unplaced.sort(key=lambda r: _loser_source_w_index(round_obj, str(r.id)))
    all_w_done = all(m.winner is not None for m in w)

    def _pop_reusable_l_row() -> Matchup | None:
        if l_open_pending_reuse:
            return l_open_pending_reuse.pop(0)
        if l_open_solo:
            return l_open_solo.pop(0)
        return None

    u = list(unplaced)
    new_l: list[Matchup] = []

    if len(u) % 2 == 1 and all_w_done and _solo_bye_count(l_open_valid + l_open_solo, "L") == 0:
        u = _order_regs_for_bye_slot(
            event=event, class_key=class_key, regs=u, bracket="L"
        )
    seed_i = _next_seed(round_obj.matchups)
    lane_counts = _lane_counts(event=event, class_key=class_key)

    while len(u) >= 2:
        a, b = u.pop(0), u.pop(0)
        reused = _pop_reusable_l_row()
        a, b = _order_lanes(a, b, counts=lane_counts, existing=reused)
        if reused:
            reused.racer_a = a
            reused.racer_b = b
            reused.seed_a = seed_i
            reused.seed_b = seed_i + 1
            reused.winner = None
            reused.is_bye = False
            new_l.append(reused)
        else:
            new_l.append(
                Matchup(
                    matchup_id=uuid.uuid4().hex,
                    racer_a=a,
                    racer_b=b,
                    bracket="L",
                    seed_a=seed_i,
                    seed_b=seed_i + 1,
                    is_bye=False,
                )
            )
        seed_i += 2

    if len(u) == 1:
        solo_reg = u[0]
        is_l_bye = (
            all_w_done
            and _solo_bye_count(l_open_valid + new_l, "L") == 0
            and _bye_count_for_fairness(event, class_key, solo_reg) == 0
        )
        if not all_w_done:
            is_l_bye = False
        reused = _pop_reusable_l_row()
        if reused:
            reused.racer_a = solo_reg
            reused.racer_b = None
            reused.seed_a = seed_i
            reused.seed_b = None
            reused.winner = None
            reused.is_bye = is_l_bye
            new_l.append(reused)
        else:
            new_l.append(
                Matchup(
                    matchup_id=uuid.uuid4().hex,
                    racer_a=solo_reg,
                    racer_b=None,
                    bracket="L",
                    seed_a=seed_i,
                    seed_b=None,
                    is_bye=is_l_bye,
                )
            )

    for leftover in l_open_pending_reuse + l_open_solo:
        if leftover not in new_l and _l_row_valid(leftover):
            new_l.append(leftover)

    _, _, c = _split_matchups(list(round_obj.matchups))
    round_obj.matchups = _join_matchups(w, l_finished + l_open_valid + new_l, c)
    round_obj.updated_at = utcnow()
    round_obj.save()


def _all_w_done_in_round(round_obj: Round) -> bool:
    w = [m for m in round_obj.matchups if m.bracket == "W"]
    return bool(w) and all(m.winner is not None for m in w)


def _active_racer_count(*, event: Event, class_key: str) -> int:
    return EventRegistration.objects(event=event, class_key=class_key, losses__lt=2).count()


def _tournament_is_complete(*, event: Event, class_key: str) -> bool:
    """True when fewer than two racers remain (grand champion decided)."""
    return _active_racer_count(event=event, class_key=class_key) < 2


def _cleanup_after_tournament_complete(*, event: Event, class_key: str) -> None:
    """
    Remove stray open W/L rows once the class has a champion.
    Championship rounds keep only completed C heats.
    """
    if not _tournament_is_complete(event=event, class_key=class_key):
        return

    for r in list(Round.objects(event=event, class_key=class_key).order_by("round_number")):
        w, l, c = _split_matchups(list(r.matchups))
        if c:
            r.matchups = [m for m in c if m.winner is not None]
        else:
            r.matchups = [m for m in w + l + c if m.winner is not None]

        if not r.matchups:
            r.delete()
        else:
            r.updated_at = utcnow()
            r.save()


def _reconcile_round_presence(
    *, event: Event, class_key: str, round_number: int, skip_if_finals: bool = True
) -> None:
    """Place active racers into open same-round W/L slots only (never the next round)."""
    if _tournament_is_complete(event=event, class_key=class_key):
        return

    if skip_if_finals and _finals_state(event=event, class_key=class_key):
        return

    round_obj = Round.objects(event=event, class_key=class_key, round_number=round_number).first()
    if not round_obj:
        return

    active = list(EventRegistration.objects(event=event, class_key=class_key, losses__lt=2))
    if len(active) < 2:
        return

    lane_counts: Optional[LaneCounts] = None
    for reg in active:
        bracket = "W" if reg.losses == 0 else "L"
        placed = _racer_ids_in_bracket_column(round_obj, bracket)
        rid = str(reg.id)
        if rid in placed:
            continue
        w, l, c = _split_matchups(list(round_obj.matchups))
        column = w if bracket == "W" else l

        open_half = next(
            (
                m
                for m in column
                if m.winner is None
                and m.racer_a
                and m.racer_b is None
                and not getattr(m, "is_bye", False)
                and str(m.racer_a.id) != rid
            ),
            None,
        )
        if open_half:
            if lane_counts is None:
                lane_counts = _lane_counts(event=event, class_key=class_key)
            open_half.racer_a, open_half.racer_b = _order_lanes(
                open_half.racer_a, reg, counts=lane_counts
            )
            open_half.is_bye = False
        elif _solo_bye_count(column, bracket) == 0:
            seed = _next_seed(round_obj.matchups)
            pending_opponent = bracket == "L" and reg.losses == 1 and not _all_w_done_in_round(
                round_obj
            )
            column.append(
                Matchup(
                    matchup_id=uuid.uuid4().hex,
                    racer_a=reg,
                    racer_b=None,
                    bracket=bracket,
                    seed_a=seed,
                    seed_b=None,
                    is_bye=not pending_opponent,
                )
            )

        if bracket == "W":
            round_obj.matchups = _join_matchups(column, l, c)
        else:
            round_obj.matchups = _join_matchups(w, column, c)

    round_obj.updated_at = utcnow()
    round_obj.save()


def _check_round_invariants(round_obj: Round) -> None:
    for bracket in ("W", "L", "C"):
        col = [m for m in round_obj.matchups if m.bracket == bracket]
        if _solo_bye_count(col, bracket) > 1:
            logger.warning(
                "Round %s class %s: multiple %s byes",
                round_obj.round_number,
                round_obj.class_key,
                bracket,
            )

        # W losers drop into L the same round — duplicates across brackets are normal.
        seen: set[str] = set()
        for m in col:
            for reg in (m.racer_a, m.racer_b):
                if not reg:
                    continue
                rid = str(reg.id)
                if rid in seen:
                    logger.warning(
                        "Round %s: duplicate racer %s in %s bracket",
                        round_obj.round_number,
                        rid,
                        bracket,
                    )
                seen.add(rid)
            if m.racer_a is None:
                logger.warning(
                    "Round %s: matchup %s missing racer_a",
                    round_obj.round_number,
                    m.matchup_id,
                )


async def _ensure_championship_round(*, event: Event, class_key: str) -> None:
    mode = _finals_state(event=event, class_key=class_key)
    if not mode:
        return

    racers = list(EventRegistration.objects(event=event, class_key=class_key, losses__lt=2))
    undefeated = [r for r in racers if r.losses == 0]
    one_loss = [r for r in racers if r.losses == 1]

    if mode == "championship":
        if len(undefeated) != 1 or len(one_loss) != 1:
            return
        finalist_a, finalist_b = undefeated[0], one_loss[0]
    else:
        if len(one_loss) != 2:
            return
        finalist_a, finalist_b = sorted(one_loss, key=lambda r: str(r.id))

    target_number = _championship_target_round_number(event=event, class_key=class_key, mode=mode)

    if mode == "championship_rematch":
        existing = Round.objects(
            event=event, class_key=class_key, round_number=target_number
        ).first()
        if existing and any(
            m.bracket == "C" and m.winner is not None for m in existing.matchups
        ):
            target_number += 1

    target = _get_or_create_round(event=event, class_key=class_key, round_number=target_number)
    w, l, c = _split_matchups(list(target.matchups))

    keep_w = [m for m in w if m.racer_b is not None or m.winner is not None]
    keep_l = [m for m in l if m.racer_b is not None or m.winner is not None]
    decided_c = [m for m in c if m.winner is not None]
    open_c = next((m for m in c if m.bracket == "C" and m.winner is None), None)
    matchup = _championship_matchup(
        finalist_a,
        finalist_b,
        lane_counts=_lane_counts(event=event, class_key=class_key),
        existing=open_c,
    )

    if open_c:
        open_c.racer_a = matchup.racer_a
        open_c.racer_b = matchup.racer_b
        target.matchups = _join_matchups(keep_w, keep_l, decided_c + [open_c])
    else:
        target.matchups = _join_matchups(keep_w, keep_l, decided_c + [matchup])

    target.updated_at = utcnow()
    target.save()

    _prune_spurious_w_bye_rounds(event=event, class_key=class_key)


async def _delete_empty_rounds(*, event: Event, class_key: str) -> None:
    for r in list(Round.objects(event=event, class_key=class_key).order_by("round_number")):
        if not r.matchups:
            r.delete()


async def _strip_undecided_championship(*, event: Event, class_key: str) -> None:
    """Remove open C matchups when the class is no longer in grand-finals."""
    if _finals_state(event=event, class_key=class_key):
        return

    for r in list(Round.objects(event=event, class_key=class_key).order_by("-round_number")):
        w, l, c = _split_matchups(list(r.matchups))
        decided_c = [m for m in c if m.winner is not None]
        if len(decided_c) == len(c):
            continue

        r.matchups = _join_matchups(w, l, decided_c)
        if not r.matchups:
            r.delete()
        else:
            r.updated_at = utcnow()
            r.save()


async def _resync_brackets_from_round(
    *, event: Event, class_key: str, from_round_number: int
) -> None:
    """Rebuild L rows and next-round columns from `from_round_number` onward."""
    max_round = (
        Round.objects(event=event, class_key=class_key).order_by("-round_number").first()
    )
    if not max_round:
        return

    for rn in range(from_round_number, max_round.round_number + 1):
        current = Round.objects(
            event=event, class_key=class_key, round_number=rn
        ).first()
        if not current:
            continue

        if any(m.bracket == "W" for m in current.matchups):
            _rebuild_losers_for_round(current)

        if rn < max_round.round_number:
            _sync_next_round_column(
                event=event,
                class_key=class_key,
                prev_round_number=rn,
                next_round_number=rn + 1,
                bracket="W",
            )
            _sync_next_round_column(
                event=event,
                class_key=class_key,
                prev_round_number=rn,
                next_round_number=rn + 1,
                bracket="L",
            )


async def on_matchup_undone(round_obj: Round, undone: Matchup) -> None:
    """Reverse bracket structure after a winner is cleared (losses already rolled back)."""
    event = round_obj.event
    class_key = round_obj.class_key

    await _resync_brackets_from_round(
        event=event, class_key=class_key, from_round_number=round_obj.round_number
    )

    await _strip_undecided_championship(event=event, class_key=class_key)

    mode = _finals_state(event=event, class_key=class_key)
    if mode:
        await _ensure_championship_round(event=event, class_key=class_key)

    _cleanup_after_tournament_complete(event=event, class_key=class_key)

    _prune_spurious_w_bye_rounds(event=event, class_key=class_key)

    await _delete_empty_rounds(event=event, class_key=class_key)

    for r in Round.objects(event=event, class_key=class_key):
        _check_round_invariants(r)


async def on_matchup_completed(round_obj: Round, completed: Matchup) -> None:
    """Single entry point after a heat is decided."""
    if not completed.winner:
        return

    event = round_obj.event
    class_key = round_obj.class_key
    round_obj.reload()

    bracket = completed.bracket

    if bracket == "W":
        loser = RoundController._get_loser(completed)
        if loser and loser.losses == 1:
            _rebuild_losers_for_round(round_obj)
            round_obj.reload()

        _sync_next_round_column(
            event=event,
            class_key=class_key,
            prev_round_number=round_obj.round_number,
            next_round_number=round_obj.round_number + 1,
            bracket="W",
        )
        _sync_next_round_column(
            event=event,
            class_key=class_key,
            prev_round_number=round_obj.round_number,
            next_round_number=round_obj.round_number + 1,
            bracket="L",
        )

    elif bracket == "L":
        _sync_next_round_column(
            event=event,
            class_key=class_key,
            prev_round_number=round_obj.round_number,
            next_round_number=round_obj.round_number + 1,
            bracket="L",
        )

    await _ensure_championship_round(event=event, class_key=class_key)

    if not _tournament_is_complete(event=event, class_key=class_key):
        _reconcile_round_presence(
            event=event, class_key=class_key, round_number=round_obj.round_number
        )

    _cleanup_after_tournament_complete(event=event, class_key=class_key)

    _prune_spurious_w_bye_rounds(event=event, class_key=class_key)

    await _delete_empty_rounds(event=event, class_key=class_key)

    for r in Round.objects(event=event, class_key=class_key):
        _check_round_invariants(r)


# ==================================================================
# RoundController
# ==================================================================

class RoundController:

    def __init__(self, round_obj: Round):
        self.round = round_obj

    async def update_matchup(self, matchup_id: str, updates: dict) -> Matchup:
        matchup = next((m for m in self.round.matchups if m.matchup_id == matchup_id), None)
        if not matchup:
            raise ValueError("Matchup not found")

        bracket = matchup.bracket

        def _validate_bracket(reg: EventRegistration | None):
            if not reg:
                return
            if bracket == "W" and reg.losses != 0:
                raise ValueError("Invalid winners bracket move")
            if bracket == "L" and reg.losses != 1:
                raise ValueError("Invalid losers bracket move")
            if bracket == "C" and reg.losses not in (0, 1):
                raise ValueError("Invalid championship bracket move")

        if "winner" in updates:
            new_winner_id = updates["winner"]
            had_winner = matchup.winner is not None

            prev_loser = self._get_loser(matchup)
            if matchup.winner and prev_loser:
                prev_loser.losses = max(0, prev_loser.losses - 1)
                if prev_loser.losses < 2:
                    prev_loser.eliminated_at = None
                prev_loser.save()

            matchup.winner = (
                EventRegistration.objects(id=new_winner_id).first()
                if new_winner_id
                else None
            )

            new_loser = self._get_loser(matchup)
            if matchup.winner and new_loser:
                new_loser.losses += 1
                if new_loser.losses == 2 and not new_loser.eliminated_at:
                    new_loser.eliminated_at = utcnow()
                new_loser.save()

            self.round.updated_at = utcnow()
            self.round.save()

            if had_winner and not matchup.winner:
                await on_matchup_undone(self.round, matchup)
            elif matchup.winner:
                await on_matchup_completed(self.round, matchup)

            self.round.reload()
            self.round.save()

            try:
                await TournamentService.broadcast_brackets(
                    event=self.round.event, class_key=self.round.class_key
                )
            except Exception:
                logger.exception(
                    "Bracket broadcast failed after heat (class=%s)",
                    self.round.class_key,
                )

            return next(
                (m for m in self.round.matchups if m.matchup_id == matchup_id),
                matchup,
            )

        if "racer_a" in updates:
            reg = EventRegistration.objects(id=updates["racer_a"]).first()
            if not reg:
                raise ValueError("Invalid racer_a")
            _validate_bracket(reg)
            matchup.racer_a = reg

        if "racer_b" in updates:
            reg = (
                EventRegistration.objects(id=updates["racer_b"]).first()
                if updates["racer_b"]
                else None
            )
            if reg and matchup.racer_a and str(reg.id) == str(matchup.racer_a.id):
                raise ValueError("Cannot assign the same registration to both slots")
            _validate_bracket(reg)
            fills_pending = (
                reg is not None
                and matchup.racer_b is None
                and matchup.racer_a is not None
                and matchup.winner is None
                and "racer_a" not in updates
            )
            if fills_pending:
                matchup.racer_a, matchup.racer_b = _order_lanes(
                    matchup.racer_a,
                    reg,
                    counts=_lane_counts(
                        event=self.round.event, class_key=self.round.class_key
                    ),
                )
            else:
                matchup.racer_b = reg
            if reg is not None:
                matchup.is_bye = False
                if updates.get("seed_b") is not None:
                    matchup.seed_b = int(updates["seed_b"])
                elif matchup.seed_b is None:
                    matchup.seed_b = int((matchup.seed_a or 0) + 1)

        self.round.updated_at = utcnow()
        self.round.save()

        try:
            await TournamentService.broadcast_brackets(
                event=self.round.event, class_key=self.round.class_key
            )
        except Exception:
            logger.exception(
                "Bracket broadcast failed after heat (class=%s)",
                self.round.class_key,
            )

        return next(
            (m for m in self.round.matchups if m.matchup_id == matchup_id),
            matchup,
        )

    async def set_winner(self, matchup_id: str, winner_id: str) -> Matchup:
        return await self.update_matchup(matchup_id, {"winner": winner_id})

    async def clear_winner(self, matchup_id: str) -> Matchup:
        return await self.update_matchup(matchup_id, {"winner": None})

    async def delete(self) -> None:
        for m in self.round.matchups:
            if not m.winner or m.racer_b is None:
                continue
            loser = self._get_loser(m)
            if loser and loser.losses > 0:
                loser.losses -= 1
                if loser.losses < 2:
                    loser.eliminated_at = None
                loser.save()

        event = self.round.event
        class_key = self.round.class_key
        self.round.delete()
        await TournamentService.broadcast_brackets(event=event, class_key=class_key)

    @staticmethod
    def _get_loser(matchup: Matchup) -> Optional[EventRegistration]:
        if not matchup.winner or not matchup.racer_b:
            return None
        return matchup.racer_b if matchup.winner.id == matchup.racer_a.id else matchup.racer_a


# ==================================================================
# TournamentService
# ==================================================================

class TournamentService:

    @staticmethod
    async def list_rounds(*, event: Event, class_key: str | None = None) -> list[Round]:
        qs = Round.objects(event=event)
        if class_key:
            qs = qs.filter(class_key=class_key)
        return qs.order_by("round_number")

    @staticmethod
    async def broadcast_brackets(*, event: Event, class_key: str | None) -> None:
        rounds = await TournamentService.list_rounds(event=event, class_key=class_key)
        payload = [BracketsBase.from_mongo(r) for r in rounds]
        await ScoreBroadcaster.broadcast_brackets_payload(
            event_id=str(event.id),
            class_key=class_key,
            rounds_payload=payload,
        )

    @staticmethod
    async def create_round_auto(*, event: Event, class_key: str) -> Optional[Round]:
        existing = Round.objects(event=event, class_key=class_key).count()
        if existing > 0:
            latest = (
                Round.objects(event=event, class_key=class_key)
                .order_by("-round_number")
                .first()
            )
            await TournamentService.broadcast_brackets(event=event, class_key=class_key)
            return latest

        active = list(EventRegistration.objects(event=event, class_key=class_key, losses__lt=2))
        if len(active) < 2:
            await TournamentService.broadcast_brackets(event=event, class_key=class_key)
            return None

        round_obj = Round(
            event=event,
            class_key=class_key,
            round_number=1,
            matchups=TournamentService._create_initial_bracket(event, class_key),
        ).save()

        await TournamentService.broadcast_brackets(event=event, class_key=class_key)
        return round_obj

    @staticmethod
    async def reset_class(*, event: Event, class_key: str) -> None:
        Round.objects(event=event, class_key=class_key).delete()
        regs = EventRegistration.objects(event=event, class_key=class_key)
        for r in regs:
            if r.losses != 0 or r.eliminated_at is not None:
                r.losses = 0
                r.eliminated_at = None
                r.save()
        await TournamentService.broadcast_brackets(event=event, class_key=class_key)

    @staticmethod
    def _create_initial_bracket(event: Event, class_key: str) -> list[Matchup]:
        regs = list(EventRegistration.objects(event=event, class_key=class_key))
        random.shuffle(regs)
        return _build_winner_round(list(enumerate(regs, start=1)))
