"""payment_id must be unique only when a checkout actually has one."""

from core.database import payment_id_index_needs_replace
from core.models.paypal import PayPalCheckout


def _payment_id_specs():
    specs = []
    for spec in PayPalCheckout._meta["index_specs"]:
        fields = spec.get("fields") or []
        names = [field[0] if isinstance(field, (list, tuple)) else field for field in fields]
        if names == ["payment_id"]:
            specs.append(spec)
    return specs


def test_payment_id_index_is_partial_unique():
    specs = _payment_id_specs()
    assert len(specs) == 1
    spec = specs[0]
    assert spec["unique"] is True
    assert not spec.get("sparse")
    assert spec["partialFilterExpression"] == {"payment_id": {"$type": "string"}}


def test_legacy_null_unique_index_is_replaced():
    assert payment_id_index_needs_replace(
        {"key": {"payment_id": 1}, "name": "payment_id_1", "unique": True, "sparse": True}
    )
    assert payment_id_index_needs_replace(
        {"key": {"payment_id": 1}, "name": "payment_id_1", "unique": True}
    )


def test_partial_string_index_is_kept():
    current = {
        "key": {"payment_id": 1},
        "name": "payment_id_1",
        "unique": True,
        "partialFilterExpression": {"payment_id": {"$type": "string"}},
    }
    assert not payment_id_index_needs_replace(current)
    numeric_type = {
        "key": {"payment_id": 1},
        "unique": True,
        "partialFilterExpression": {"payment_id": {"$type": 2}},
    }
    assert not payment_id_index_needs_replace(numeric_type)


def test_other_indexes_are_left_alone():
    assert not payment_id_index_needs_replace({"key": {"_id": 1}, "name": "_id_"})
    assert not payment_id_index_needs_replace(
        {"key": {"paypal_order_id": 1}, "unique": True}
    )
