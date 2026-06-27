"""Tests for registration pricing computation."""

from unittest.mock import MagicMock, patch

from core.controllers.registration_controller import EventRegistrationController


@patch("core.controllers.registration_controller.HydroDragsConfig")
def test_compute_registration_pricing_includes_spectator_prices(mock_config_cls):
    config = MagicMock()
    config.promo_codes = []
    config.ihra_membership_price = 50.0
    config.spectator_single_day_price = 35.0
    config.spectator_weekend_price = 45.0
    mock_config_cls.get.return_value = config

    event_class = MagicMock()
    event_class.key = "pro_spec"
    event_class.name = "Pro Spec"
    event_class.price = 100.0
    event_class.is_active = True

    event = MagicMock()
    event.classes = [event_class]

    controller = EventRegistrationController(event=event)
    result = controller.compute_registration_pricing(
        class_entries_map={"pro_spec": "pwc-1"},
        spectator_single_day_passes=2,
        spectator_weekend_passes=1,
    )

    assert result["total_amount"] == 100.0 + 2 * 35.0 + 1 * 45.0
    assert result["spectator_single_day_price"] == 35.0
    assert result["spectator_weekend_price"] == 45.0
    assert any(item["type"] == "spectator_single_day" for item in result["line_items"])


@patch("core.services.spectator_checkout_service.HydroDragsConfig")
def test_compute_spectator_pricing(mock_config_cls):
    from core.services.spectator_checkout_service import compute_spectator_pricing

    config = MagicMock()
    config.spectator_single_day_price = 30.0
    config.spectator_weekend_price = 40.0
    mock_config_cls.get.return_value = config

    result = compute_spectator_pricing(single_day_passes=1, weekend_passes=0)
    assert result["total_amount"] == 30.0
    assert len(result["line_items"]) == 1
