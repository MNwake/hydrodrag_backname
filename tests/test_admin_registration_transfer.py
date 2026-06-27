"""Tests for admin registration transfer."""

from unittest.mock import MagicMock, patch

import pytest

from core.services.admin_registration_transfer_service import transfer_event_registration


def _mock_event(class_key="stock", class_name="Stock", price=100.0):
    event_class = MagicMock()
    event_class.key = class_key
    event_class.name = class_name
    event_class.price = price
    event_class.is_active = True
    event = MagicMock()
    event.classes = [event_class]
    return event


def _mock_reg():
    reg = MagicMock()
    reg.id = "reg1"
    reg.event = _mock_event()
    reg.racer = MagicMock(id="old_racer")
    reg.class_key = "stock"
    reg.class_name = "Stock"
    reg.price = 100.0
    reg.pwc_identifier = "187"
    reg.save = MagicMock()
    return reg


@patch("core.services.admin_registration_transfer_service.EventRegistration")
@patch("core.services.admin_registration_transfer_service.resolve_racer_pwc_identifier")
@patch("core.services.admin_registration_transfer_service.Racer")
def test_transfer_updates_racer_and_pwc(mock_racer_cls, mock_resolve, mock_reg_cls):
    reg = _mock_reg()
    new_racer = MagicMock(id="new_racer")
    mock_racer_cls.objects.return_value.first.return_value = new_racer
    mock_resolve.return_value = "2019 Seadoo"
    mock_reg_cls.objects.return_value.first.return_value = None

    result = transfer_event_registration(
        reg,
        target_racer_id="new_racer",
        pwc_id="2019 Seadoo",
    )

    assert result is reg
    assert reg.racer is new_racer
    assert reg.pwc_identifier == "2019 Seadoo"
    reg.save.assert_called_once()


@patch("core.services.admin_registration_transfer_service.EventRegistration")
@patch("core.services.admin_registration_transfer_service.Racer")
def test_transfer_rejects_duplicate(mock_racer_cls, mock_reg_cls):
    reg = _mock_reg()
    mock_racer_cls.objects.return_value.first.return_value = MagicMock(id="new_racer")
    mock_reg_cls.objects.return_value.first.return_value = MagicMock()

    with pytest.raises(ValueError, match="already has a registration"):
        transfer_event_registration(
            reg,
            target_racer_id="new_racer",
            pwc_id="187",
        )
