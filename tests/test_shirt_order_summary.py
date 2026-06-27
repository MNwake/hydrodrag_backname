from types import SimpleNamespace

from core.services.shirt_order_service import summarize_shirt_orders


class TestShirtOrderSummary:
    def test_size_aggregation(self):
        orders = [
            SimpleNamespace(shirt_size="M", quantity=2, unit_price=20.0),
            SimpleNamespace(shirt_size="L", quantity=1, unit_price=25.0),
            SimpleNamespace(shirt_size="M", quantity=1, unit_price=20.0),
        ]
        s = summarize_shirt_orders(orders)
        assert s["total_orders"] == 3
        assert s["total_quantity"] == 4
        assert s["by_size"]["M"] == 3
        assert s["by_size"]["L"] == 1
        assert s["total_revenue"] == 85.0
