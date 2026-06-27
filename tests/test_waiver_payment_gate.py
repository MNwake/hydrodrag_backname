"""Tests for payment gate requiring signed event waiver."""

from types import SimpleNamespace
from unittest.mock import patch

import pytest
from fastapi import HTTPException

from core.services.waiver_service import require_signed_waiver_for_payment


class TestPaymentGate:
    def test_rejects_without_signed_waiver(self):
        event = SimpleNamespace(id="e1")
        racer = SimpleNamespace(id="r1")
        with patch(
            "core.services.waiver_service.has_signed_event_waiver",
            return_value=False,
        ):
            with pytest.raises(HTTPException) as exc:
                require_signed_waiver_for_payment(event, racer)
            assert exc.value.status_code == 400

    def test_allows_with_signed_waiver(self):
        event = SimpleNamespace(id="e1")
        racer = SimpleNamespace(id="r1")
        with patch(
            "core.services.waiver_service.has_signed_event_waiver",
            return_value=True,
        ):
            require_signed_waiver_for_payment(event, racer)
