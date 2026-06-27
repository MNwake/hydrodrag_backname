"""Tests for payment status helpers and orchestrator utilities."""

from datetime import timedelta
from unittest.mock import MagicMock, patch

import pytest

from core.constants.payment_status import PaymentStatus, TERMINAL_STATUSES
from core.services.mobile_payment_orchestrator import (
    expire_checkout_if_needed,
    transition_checkout,
)


def test_terminal_statuses_include_expired():
    assert PaymentStatus.EXPIRED in TERMINAL_STATUSES


@patch("core.services.mobile_payment_orchestrator.utcnow")
@patch("core.services.mobile_payment_orchestrator.log_payment_transition")
def test_expire_checkout_if_needed_marks_expired(mock_log, mock_now):
    from datetime import datetime, timezone

    now = datetime(2026, 1, 1, 12, 0, tzinfo=timezone.utc)
    mock_now.return_value = now
    checkout = MagicMock()
    checkout.effective_status.return_value = PaymentStatus.PENDING
    checkout.is_captured = False
    checkout.expires_at = now - timedelta(minutes=1)
    checkout.status = PaymentStatus.PENDING
    checkout.status_history = []

    with patch(
        "core.services.mobile_payment_orchestrator.transition_checkout",
    ) as mock_transition:
        mock_transition.return_value = checkout
        expire_checkout_if_needed(checkout, source="expiration")
        mock_transition.assert_called_once()


@patch("core.services.mobile_payment_orchestrator.utcnow")
@patch("core.services.mobile_payment_orchestrator.log_payment_transition")
def test_expire_checkout_if_needed_handles_naive_expires_at(mock_log, mock_now):
    from datetime import datetime, timezone

    now = datetime(2026, 1, 1, 12, 0, tzinfo=timezone.utc)
    mock_now.return_value = now
    checkout = MagicMock()
    checkout.effective_status.return_value = PaymentStatus.PENDING
    checkout.is_captured = False
    checkout.expires_at = datetime(2026, 1, 1, 11, 59)  # naive UTC from MongoDB
    checkout.status = PaymentStatus.PENDING
    checkout.status_history = []

    with patch(
        "core.services.mobile_payment_orchestrator.transition_checkout",
    ) as mock_transition:
        mock_transition.return_value = checkout
        expire_checkout_if_needed(checkout, source="expiration")
        mock_transition.assert_called_once()


@patch("core.services.mobile_payment_orchestrator.log_payment_transition")
def test_transition_checkout_appends_history(mock_log):
    checkout = MagicMock()
    checkout.effective_status.return_value = PaymentStatus.PENDING
    checkout.status = PaymentStatus.PENDING
    checkout.status_history = []
    checkout.payment_id = "pay-1"
    checkout.paypal_order_id = "PP-1"
    checkout.event = None
    checkout.racer = None
    checkout.payment_type = "registration"

    def save_side_effect():
        checkout.status = PaymentStatus.APPROVAL_PENDING

    checkout.save.side_effect = save_side_effect

    with patch("core.services.mobile_payment_orchestrator.utcnow") as mock_now:
        mock_now.return_value = MagicMock(isoformat=lambda: "2026-01-01T00:00:00")
        result = transition_checkout(
            checkout,
            PaymentStatus.APPROVAL_PENDING,
            source="mobile",
        )
    assert result is checkout
    checkout.save.assert_called_once()
    mock_log.assert_called_once()
