"""A racer may keep the same race number on more than one ski."""

from unittest.mock import MagicMock

import pytest

from core.controllers.racer_controller import RacerController


def _racer(pwc_ids: list[str] | None = None) -> MagicMock:
    racer = MagicMock()
    racer.pwc_id = list(pwc_ids or [])
    return racer


@pytest.mark.asyncio
async def test_add_pwc_allows_the_same_number_twice():
    racer = _racer(["187"])
    await RacerController(racer).add_pwc("187")
    assert racer.pwc_id == ["187", "187"]
    racer.save.assert_called_once()


@pytest.mark.asyncio
async def test_update_pwc_by_index_changes_only_that_slot():
    racer = _racer(["187", "42", "187"])
    await RacerController(racer).update_pwc("187", "188", index=2)
    assert racer.pwc_id == ["187", "42", "188"]


@pytest.mark.asyncio
async def test_update_pwc_rejects_index_that_holds_a_different_number():
    racer = _racer(["187", "42"])
    with pytest.raises(ValueError, match="not found"):
        await RacerController(racer).update_pwc("187", "188", index=1)
    assert racer.pwc_id == ["187", "42"]
    racer.save.assert_not_called()


@pytest.mark.asyncio
async def test_delete_pwc_by_index_removes_only_that_slot():
    racer = _racer(["187", "42", "187"])
    await RacerController(racer).delete_pwc("187", index=2)
    assert racer.pwc_id == ["187", "42"]


@pytest.mark.asyncio
async def test_update_without_index_still_changes_the_first_match():
    racer = _racer(["187", "42", "187"])
    await RacerController(racer).update_pwc("187", "188")
    assert racer.pwc_id == ["188", "42", "187"]
