"""Results rebuild must tolerate matchups that point at deleted registrations."""

from types import SimpleNamespace

from core.services.event_results import _matchup_loser_id, _stored_ref_id


class _Ref:
    def __init__(self, ref_id: str):
        self.id = ref_id


def _matchup(**fields):
    return SimpleNamespace(_data=fields)


def test_stored_ref_id_does_not_require_the_target_document():
    matchup = _matchup(winner=_Ref("69b34320564009fc760982e2"))
    assert _stored_ref_id(matchup, "winner") == "69b34320564009fc760982e2"
    assert _stored_ref_id(matchup, "racer_b") is None


def test_loser_id_uses_stored_refs_when_winner_registration_is_gone():
    gone = "69b34320564009fc760982e2"
    survivor = "69b34320564009fc760982e3"
    matchup = _matchup(
        winner=_Ref(gone),
        racer_a=_Ref(survivor),
        racer_b=_Ref(gone),
    )
    assert _matchup_loser_id(matchup, gone) == survivor
