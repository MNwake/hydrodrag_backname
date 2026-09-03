"""Tests for PayPal checkout reconciliation."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest

from core.constants.payment_status import PaymentStatus
from core.services.paypal_checkout_reconciliation_service import (
    checkout_needs_reconciliation,
    reconcile_checkout,
    reconcile_paypal_checkouts,
)
from core.services.paypal_order_status import (
    paypal_order_is_abandonable_created,
    paypal_order_is_completed,
)


def _checkout(
    *,
    order_id: str = "PP-ORDER-1",
    is_captured: bool = False,
    capture_processing: bool = False,
    status: str | None = PaymentStatus.PENDING,
    created_at: datetime | None = None,
):
    checkout = MagicMock()
    checkout.paypal_order_id = order_id
    checkout.is_captured = is_captured
    checkout.capture_processing = capture_processing
    checkout.status = status
    checkout.created_at = created_at or datetime(2026, 1, 1, 10, 0, tzinfo=timezone.utc)
    checkout.effective_status.return_value = status or "pending"
    checkout.status_history = []
    checkout.save = MagicMock()
    return checkout


def _settings(timeout_minutes: int = 60):
    settings = MagicMock()
    settings.paypal_checkout_abandon_timeout_minutes = timeout_minutes
    return settings


def test_paypal_order_is_completed_detects_completed_status():
    assert paypal_order_is_completed({"status": "COMPLETED"}) is True


def test_paypal_order_is_abandonable_created_requires_created_without_capture():
    assert paypal_order_is_abandonable_created({"status": "CREATED"}) is True
    assert paypal_order_is_abandonable_created({"status": "APPROVED"}) is False
    assert paypal_order_is_abandonable_created(
        {
            "status": "CREATED",
            "purchase_units": [{"payments": {"captures": [{"status": "PENDING"}]}}],
        }
    ) is False


def test_checkout_needs_reconciliation_skips_captured():
    checkout = _checkout(is_captured=True)
    assert checkout_needs_reconciliation(checkout) is False


@pytest.mark.asyncio
@patch("core.services.paypal_checkout_reconciliation_service.transition_checkout")
@patch("core.services.paypal_checkout_reconciliation_service.utcnow")
async def test_reconcile_marks_abandoned_checkout(mock_now, mock_transition):
    now = datetime(2026, 1, 1, 12, 0, tzinfo=timezone.utc)
    mock_now.return_value = now
    checkout = _checkout(
        status=PaymentStatus.CREATED,
        created_at=now - timedelta(minutes=90),
    )
    checkout.effective_status.return_value = PaymentStatus.CREATED

    paypal = AsyncMock()
    paypal.get_order.return_value = {"status": "CREATED"}

    result = await reconcile_checkout(
        checkout,
        paypal_service=paypal,
        settings=_settings(timeout_minutes=60),
    )

    assert result["action"] == "abandoned"
    mock_transition.assert_called_once()
    assert mock_transition.call_args.args[1] == PaymentStatus.ABANDONED


@pytest.mark.asyncio
@patch("core.services.paypal_checkout_reconciliation_service.finalize_uncaptured_checkout")
async def test_reconcile_recovers_completed_payment_without_webhook(mock_finalize):
    checkout = _checkout(status=PaymentStatus.APPROVED)
    checkout.effective_status.return_value = PaymentStatus.APPROVED

    paypal = AsyncMock()
    paypal.get_order.return_value = {"status": "COMPLETED"}
    mock_finalize.return_value = {"status": "captured"}

    settings = _settings()
    result = await reconcile_checkout(
        checkout,
        paypal_service=paypal,
        settings=settings,
    )

    assert result["action"] == "finalized"
    mock_finalize.assert_awaited_once_with(
        checkout.paypal_order_id,
        send_email=True,
        paypal_service=paypal,
        settings=settings,
    )


@pytest.mark.asyncio
@patch("core.services.paypal_checkout_reconciliation_service.transition_checkout")
@patch("core.services.paypal_checkout_reconciliation_service.utcnow")
async def test_reconcile_does_not_abandon_capture_pending(mock_now, mock_transition):
    now = datetime(2026, 1, 1, 12, 0, tzinfo=timezone.utc)
    mock_now.return_value = now
    checkout = _checkout(
        status=PaymentStatus.CAPTURE_PENDING,
        created_at=now - timedelta(minutes=180),
    )
    checkout.effective_status.return_value = PaymentStatus.CAPTURE_PENDING

    paypal = AsyncMock()
    paypal.get_order.return_value = {"status": "CREATED"}

    result = await reconcile_checkout(
        checkout,
        paypal_service=paypal,
        settings=_settings(),
    )

    assert result["action"] == "unchanged"
    assert result["reason"] == "actively_processing"
    mock_transition.assert_not_called()
    paypal.get_order.assert_awaited_once()


@pytest.mark.asyncio
@patch("core.services.paypal_checkout_reconciliation_service.transition_checkout")
@patch("core.services.paypal_checkout_reconciliation_service.utcnow")
async def test_reconcile_marks_expired_when_paypal_order_missing(mock_now, mock_transition):
    now = datetime(2026, 1, 1, 12, 0, tzinfo=timezone.utc)
    mock_now.return_value = now
    checkout = _checkout(
        status=PaymentStatus.PENDING,
        created_at=now - timedelta(minutes=120),
    )
    checkout.effective_status.return_value = PaymentStatus.PENDING

    paypal = AsyncMock()
    response = httpx.Response(404, request=httpx.Request("GET", "https://paypal.test/order"))
    paypal.get_order.side_effect = httpx.HTTPStatusError(
        "not found",
        request=response.request,
        response=response,
    )

    result = await reconcile_checkout(
        checkout,
        paypal_service=paypal,
        settings=_settings(),
    )

    assert result["action"] == "canceled"
    mock_transition.assert_called_once()
    assert mock_transition.call_args.args[1] == PaymentStatus.CANCELED


@pytest.mark.asyncio
@patch("core.services.paypal_checkout_reconciliation_service.transition_checkout")
@patch("core.services.paypal_checkout_reconciliation_service.utcnow")
async def test_reconcile_idempotent_after_abandoned(mock_now, mock_transition):
    now = datetime(2026, 1, 1, 12, 0, tzinfo=timezone.utc)
    mock_now.return_value = now
    checkout = _checkout(
        status=PaymentStatus.ABANDONED,
        created_at=now - timedelta(minutes=180),
    )
    checkout.effective_status.return_value = PaymentStatus.ABANDONED

    paypal = AsyncMock()

    result = await reconcile_checkout(
        checkout,
        paypal_service=paypal,
        settings=_settings(),
    )

    assert result["action"] == "skipped"
    paypal.get_order.assert_not_called()
    mock_transition.assert_not_called()


@pytest.mark.asyncio
@patch("core.services.paypal_checkout_reconciliation_service.finalize_uncaptured_checkout")
async def test_reconcile_is_idempotent_for_captured_checkout(mock_finalize):
    checkout = _checkout(is_captured=True, status=PaymentStatus.COMPLETED)
    checkout.effective_status.return_value = PaymentStatus.COMPLETED

    paypal = AsyncMock()

    result = await reconcile_checkout(
        checkout,
        paypal_service=paypal,
        settings=_settings(),
    )

    assert result["action"] == "skipped"
    paypal.get_order.assert_not_called()
    mock_finalize.assert_not_called()


@pytest.mark.asyncio
@patch("core.services.paypal_checkout_reconciliation_service.reconcile_checkout")
@patch("core.services.paypal_checkout_reconciliation_service.PayPalCheckout")
async def test_batch_reconcile_skips_terminal_checkouts(mock_model, mock_reconcile):
    active = _checkout(status=PaymentStatus.PENDING)
    active.effective_status.return_value = PaymentStatus.PENDING
    abandoned = _checkout(status=PaymentStatus.ABANDONED)
    abandoned.effective_status.return_value = PaymentStatus.ABANDONED

    mock_model.objects.return_value.order_by.return_value.limit.return_value = [
        active,
        abandoned,
    ]
    mock_reconcile.return_value = {"action": "unchanged"}

    counts = await reconcile_paypal_checkouts(settings=_settings())

    assert counts["examined"] == 1
    assert counts["skipped"] == 1
    mock_reconcile.assert_awaited_once()
