"""Lane balancing for bracket matchups (racer_a = lane 1, racer_b = lane 2)."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import patch

from core.controllers.round_controller import (
    _lane_counts_from_matchups,
    _order_lanes,
)


def _reg(rid: str) -> SimpleNamespace:
    return SimpleNamespace(id=rid)


def _heat(a, b=None, winner=None) -> SimpleNamespace:
    return SimpleNamespace(racer_a=a, racer_b=b, winner=winner)


A, B, C, D = _reg("a"), _reg("b"), _reg("c"), _reg("d")


def test_counts_only_raced_heats():
    counts = _lane_counts_from_matchups(
        [
            _heat(A, B, winner=A),
            _heat(C, D, winner=D),
            _heat(A, C, winner=None),  # not raced yet
            _heat(B, None, winner=B),  # bye / walkover
            _heat(D, None, winner=None),  # awaiting opponent
        ]
    )
    assert counts == {"a": (1, 0), "b": (0, 1), "c": (1, 0), "d": (0, 1)}


def test_racer_who_ran_lane_1_moves_to_lane_2():
    counts = _lane_counts_from_matchups([_heat(A, C, winner=A), _heat(D, B, winner=B)])
    assert _order_lanes(A, B, counts=counts) == (B, A)


def test_higher_balance_takes_lane_2_regardless_of_input_order():
    counts = {"a": (2, 0), "b": (1, 1)}
    assert _order_lanes(A, B, counts=counts) == (B, A)
    assert _order_lanes(B, A, counts=counts) == (B, A)


def test_tie_with_new_pair_is_random():
    counts = {"a": (1, 0), "b": (1, 0)}
    with patch("core.controllers.round_controller.random.random", return_value=0.1):
        assert _order_lanes(A, B, counts=counts) == (A, B)
    with patch("core.controllers.round_controller.random.random", return_value=0.9):
        assert _order_lanes(A, B, counts=counts) == (B, A)


def test_tie_keeps_existing_order_for_same_pair():
    counts = {}
    existing = _heat(B, A)
    with patch("core.controllers.round_controller.random.random", side_effect=[0.1, 0.9, 0.1]):
        for _ in range(3):
            assert _order_lanes(A, B, counts=counts, existing=existing) == (B, A)


def test_tie_with_different_existing_pair_is_random():
    existing = _heat(C, D)
    with patch("core.controllers.round_controller.random.random", return_value=0.9):
        assert _order_lanes(A, B, counts={}, existing=existing) == (B, A)


def test_decided_heat_is_never_reordered():
    counts = {"a": (3, 0), "b": (0, 3)}
    existing = _heat(A, B, winner=B)
    assert _order_lanes(A, B, counts=counts, existing=existing) == (A, B)
    assert _order_lanes(B, A, counts=counts, existing=existing) == (A, B)


def test_balance_overrides_existing_undecided_order():
    counts = {"a": (1, 0), "b": (0, 1)}
    existing = _heat(A, B)
    assert _order_lanes(A, B, counts=counts, existing=existing) == (B, A)
