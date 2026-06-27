"""Tests for PayPal webhook signature verification."""

from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from core.services.paypal_webhook_verification import (
    PayPalWebhookVerificationError,
    verify_paypal_webhook_signature,
)


@pytest.mark.asyncio
async def test_verify_rejects_missing_headers():
    with patch("core.services.paypal_webhook_verification.settings") as mock_settings:
        mock_settings.paypal_webhook_id = "WH-123"
        with pytest.raises(PayPalWebhookVerificationError, match="Missing PayPal webhook headers"):
            await verify_paypal_webhook_signature(
                headers={},
                body=b"{}",
                payload={"event_type": "TEST"},
            )


@pytest.mark.asyncio
async def test_verify_rejects_when_webhook_id_not_configured():
    with patch("core.services.paypal_webhook_verification.settings") as mock_settings:
        mock_settings.paypal_webhook_id = None
        with pytest.raises(PayPalWebhookVerificationError, match="not configured"):
            await verify_paypal_webhook_signature(
                headers={"paypal-transmission-id": "t1"},
                body=b"{}",
                payload={},
            )


@pytest.mark.asyncio
async def test_verify_accepts_success_response():
    headers = {
        "paypal-transmission-id": "t1",
        "paypal-transmission-time": "2026-01-01T00:00:00Z",
        "paypal-transmission-sig": "sig",
        "paypal-cert-url": "https://cert",
        "paypal-auth-algo": "SHA256withRSA",
    }
    payload = {"event_type": "CHECKOUT.ORDER.APPROVED", "id": "evt-1"}

    mock_client = MagicMock()
    mock_client.__aenter__ = AsyncMock(return_value=mock_client)
    mock_client.__aexit__ = AsyncMock(return_value=None)
    token_resp = MagicMock()
    token_resp.raise_for_status = MagicMock()
    token_resp.json.return_value = {"access_token": "tok"}
    verify_resp = MagicMock()
    verify_resp.raise_for_status = MagicMock()
    verify_resp.json.return_value = {"verification_status": "SUCCESS"}
    mock_client.post = AsyncMock(side_effect=[token_resp, verify_resp])

    with patch("core.services.paypal_webhook_verification.settings") as mock_settings:
        mock_settings.paypal_webhook_id = "WH-123"
        mock_settings.paypal_base_url = "https://api-m.sandbox.paypal.com"
        mock_settings.paypal_client_id = "cid"
        mock_settings.paypal_secret = "sec"
        with patch(
            "core.services.paypal_webhook_verification.httpx.AsyncClient",
            return_value=mock_client,
        ):
            await verify_paypal_webhook_signature(
                headers=headers,
                body=b"{}",
                payload=payload,
            )


@pytest.mark.asyncio
async def test_verify_rejects_failed_verification_status():
    headers = {
        "paypal-transmission-id": "t1",
        "paypal-transmission-time": "2026-01-01T00:00:00Z",
        "paypal-transmission-sig": "sig",
        "paypal-cert-url": "https://cert",
        "paypal-auth-algo": "SHA256withRSA",
    }

    mock_client = MagicMock()
    mock_client.__aenter__ = AsyncMock(return_value=mock_client)
    mock_client.__aexit__ = AsyncMock(return_value=None)
    token_resp = MagicMock()
    token_resp.raise_for_status = MagicMock()
    token_resp.json.return_value = {"access_token": "tok"}
    verify_resp = MagicMock()
    verify_resp.raise_for_status = MagicMock()
    verify_resp.json.return_value = {"verification_status": "FAILURE"}
    mock_client.post = AsyncMock(side_effect=[token_resp, verify_resp])

    with patch("core.services.paypal_webhook_verification.settings") as mock_settings:
        mock_settings.paypal_webhook_id = "WH-123"
        mock_settings.paypal_base_url = "https://api-m.sandbox.paypal.com"
        mock_settings.paypal_client_id = "cid"
        mock_settings.paypal_secret = "sec"
        with patch(
            "core.services.paypal_webhook_verification.httpx.AsyncClient",
            return_value=mock_client,
        ):
            with pytest.raises(PayPalWebhookVerificationError, match="verification failed"):
                await verify_paypal_webhook_signature(
                    headers=headers,
                    body=b"{}",
                    payload={"event_type": "TEST"},
                )
