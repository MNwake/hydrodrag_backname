from types import SimpleNamespace

from core.services.dashboard_metrics import PricingConfig
from core.services.registration_payment_status import resolve_registration_payment_info


def _reg(**kwargs):
    defaults = {
        "price": 250.0,
        "is_paid": False,
        "class_key": "pro_stock",
        "payment": None,
        "registration_source": "mobile",
        "admin_payment_method": None,
    }
    defaults.update(kwargs)
    return SimpleNamespace(**defaults)


def _checkout(**kwargs):
    defaults = {
        "discount_applied": 0.0,
        "promo_code": None,
        "total_amount": 250.0,
        "is_captured": True,
        "class_entries": {"pro_stock": "pwc1"},
        "paypal_order_id": "PAY-123",
    }
    defaults.update(kwargs)
    return SimpleNamespace(**defaults)


class TestRegistrationPaymentStatus:
    def test_pending_unpaid(self):
        info = resolve_registration_payment_info(_reg(is_paid=False))
        assert info.payment_status == "pending"

    def test_free_captured_zero(self):
        checkout = _checkout(total_amount=0.0, discount_applied=250.0)
        info = resolve_registration_payment_info(
            _reg(is_paid=True, payment=checkout, price=250.0)
        )
        assert info.payment_status in ("free", "promo")
        assert info.amount_collected == 0.0

    def test_complimentary_admin(self):
        checkout = _checkout(
            total_amount=0.0,
            paypal_order_id="COMP-abc",
            discount_applied=250.0,
        )
        info = resolve_registration_payment_info(
            _reg(
                is_paid=True,
                payment=checkout,
                registration_source="admin",
                admin_payment_method="complimentary",
            )
        )
        assert info.payment_status == "complimentary"

    def test_paid_captured(self):
        checkout = _checkout(total_amount=250.0, is_captured=True)
        info = resolve_registration_payment_info(
            _reg(is_paid=True, payment=checkout),
            config=PricingConfig(),
            event=SimpleNamespace(
                classes=[SimpleNamespace(key="pro_stock", price=250.0, is_active=True)]
            ),
        )
        assert info.payment_status == "paid"
        assert info.amount_collected == 250.0
