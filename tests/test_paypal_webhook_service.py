from core.services.paypal_webhook_service import extract_paypal_order_id


def test_extract_order_id_from_checkout_resource():
    payload = {
        "event_type": "CHECKOUT.ORDER.APPROVED",
        "resource": {"id": "3W9144532D679930Y"},
    }
    assert extract_paypal_order_id(payload) == "3W9144532D679930Y"


def test_extract_order_id_from_supplementary():
    payload = {
        "event_type": "PAYMENT.CAPTURE.COMPLETED",
        "resource": {
            "id": "CAP-123",
            "supplementary_data": {"related_ids": {"order_id": "3W9144532D679930Y"}},
        },
    }
    assert extract_paypal_order_id(payload) == "3W9144532D679930Y"
