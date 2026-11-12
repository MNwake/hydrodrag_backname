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


def _promo(code, promo_type, active=True):
    promo = MagicMock()
    promo.code = code
    promo.type = promo_type
    promo.is_active = active
    return promo


def _ihra_promo(code="IHRA29", active=True):
    return _promo(code, "ihra_membership", active)


def _class(key, name, price):
    event_class = MagicMock()
    event_class.key = key
    event_class.name = name
    event_class.price = price
    event_class.is_active = True
    return event_class


def _config(promos, *, ihra_price=85.0, day_price=0.0, weekend_price=35.0):
    config = MagicMock()
    config.promo_codes = promos
    config.ihra_membership_price = ihra_price
    config.spectator_single_day_price = day_price
    config.spectator_weekend_price = weekend_price
    return config


@patch("core.controllers.registration_controller.HydroDragsConfig")
def test_ihra29_zeros_membership_and_leaves_class_price(mock_config_cls):
    config = MagicMock()
    config.promo_codes = [_ihra_promo()]
    config.ihra_membership_price = 85.0
    config.spectator_single_day_price = 0.0
    config.spectator_weekend_price = 35.0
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
        purchase_ihra_membership=True,
        promo_code="ihra29",
    )

    assert result["promo_valid"] is True
    assert result["promo_code"] == "IHRA29"
    assert result["total_amount"] == 100.0
    assert result["discount_amount"] == 85.0
    assert result["membership_discount"] == 85.0
    membership = next(item for item in result["line_items"] if item["type"] == "ihra_membership")
    waiver = next(item for item in result["line_items"] if item["type"] == "discount")
    assert membership["amount"] == 85.0
    assert waiver["amount"] == -85.0


@patch("core.controllers.registration_controller.HydroDragsConfig")
def test_ihra29_does_not_discount_classes_without_membership(mock_config_cls):
    config = MagicMock()
    config.promo_codes = [_ihra_promo()]
    config.ihra_membership_price = 85.0
    config.spectator_single_day_price = 0.0
    config.spectator_weekend_price = 35.0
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
        purchase_ihra_membership=False,
        promo_code="IHRA29",
    )

    assert result["promo_valid"] is True
    assert result["total_amount"] == 100.0
    assert result["membership_discount"] == 0.0
    assert not any(item["type"] == "discount" for item in result["line_items"])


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


def _two_class_event():
    event = MagicMock()
    event.classes = [
        _class("pro_spec", "Pro Spec", 100.0),
        _class("amateur", "Amateur", 40.0),
    ]
    return event


def _quote(event, config, **kwargs):
    with patch("core.controllers.registration_controller.HydroDragsConfig") as mock_config_cls:
        mock_config_cls.get.return_value = config
        controller = EventRegistrationController(event=event)
        return controller.compute_registration_pricing(
            class_entries_map={"pro_spec": "pwc-1", "amateur": "pwc-2"},
            **kwargs,
        )


def test_single_class_and_ihra_stack_and_leave_other_charges():
    result = _quote(
        _two_class_event(),
        _config(
            [_promo("SINGLE", "single_class"), _ihra_promo()],
            weekend_price=35.0,
        ),
        purchase_ihra_membership=True,
        spectator_weekend_passes=1,
        promo_codes=["single", "ihra29"],
    )

    assert result["promo_valid"] is True
    assert result["promo_error"] is None
    assert result["promo_codes"] == ["SINGLE", "IHRA29"]
    assert result["promo_code"] == "SINGLE,IHRA29"
    assert result["class_discount"] == 40.0
    assert result["membership_discount"] == 85.0
    assert result["discount_amount"] == 125.0
    assert result["total_amount"] == 100.0 + 35.0
    discounts = [item for item in result["line_items"] if item["type"] == "discount"]
    assert [item["amount"] for item in discounts] == [-40.0, -85.0]
    spectator = next(item for item in result["line_items"] if item["type"] == "spectator_weekend")
    assert spectator["amount"] == 35.0


def test_all_classes_and_ihra_zero_classes_and_membership():
    result = _quote(
        _two_class_event(),
        _config([_promo("ALL", "all_classes"), _ihra_promo()]),
        purchase_ihra_membership=True,
        promo_codes=["ALL", "IHRA29"],
    )

    assert result["promo_valid"] is True
    assert result["promo_code"] == "ALL,IHRA29"
    assert result["class_discount"] == 140.0
    assert result["membership_discount"] == 85.0
    assert result["total_amount"] == 0.0


def test_second_class_code_is_rejected_and_first_discount_remains():
    result = _quote(
        _two_class_event(),
        _config([
            _promo("SINGLE", "single_class"),
            _promo("ALL", "all_classes"),
            _promo("OTHER", "single_class"),
        ]),
        promo_codes=["SINGLE", "ALL"],
    )

    assert result["promo_valid"] is False
    assert result["promo_error"] == "class_limit"
    assert result["promo_codes"] == ["SINGLE"]
    assert result["promo_code"] == "SINGLE"
    assert result["class_discount"] == 40.0

    second_single = _quote(
        _two_class_event(),
        _config([
            _promo("SINGLE", "single_class"),
            _promo("OTHER", "single_class"),
        ]),
        promo_codes=["SINGLE", "OTHER"],
    )
    assert second_single["promo_error"] == "class_limit"
    assert second_single["promo_codes"] == ["SINGLE"]
    assert second_single["class_discount"] == 40.0


def test_second_ihra_code_is_rejected():
    result = _quote(
        _two_class_event(),
        _config([_ihra_promo(), _ihra_promo("IHRA30")]),
        purchase_ihra_membership=True,
        promo_codes=["IHRA29", "IHRA30"],
    )

    assert result["promo_valid"] is False
    assert result["promo_error"] == "ihra_limit"
    assert result["promo_codes"] == ["IHRA29"]
    assert result["promo_code"] == "IHRA29"
    assert result["membership_discount"] == 85.0
    assert result["class_discount"] == 0.0


def test_duplicate_promo_code_is_rejected():
    result = _quote(
        _two_class_event(),
        _config([_ihra_promo()]),
        purchase_ihra_membership=True,
        promo_codes=["IHRA29", "ihra29"],
    )

    assert result["promo_valid"] is False
    assert result["promo_error"] == "duplicate"
    assert result["promo_codes"] == ["IHRA29"]
    assert result["membership_discount"] == 85.0
