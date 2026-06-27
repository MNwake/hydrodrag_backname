"""Verify PayPal webhook signatures before processing events."""

from __future__ import annotations

import logging

import httpx

from utils.dependencies import settings

logger = logging.getLogger(__name__)


class PayPalWebhookVerificationError(Exception):
    """Raised when webhook signature verification fails."""


async def verify_paypal_webhook_signature(
    *,
    headers: dict[str, str],
    body: bytes,
    payload: dict,
) -> None:
    """
    Validate PayPal webhook using POST /v1/notifications/verify-webhook-signature.
    Raises PayPalWebhookVerificationError when verification fails.
    """
    webhook_id = settings.paypal_webhook_id
    if not webhook_id:
        raise PayPalWebhookVerificationError("PayPal webhook ID is not configured")

    transmission_id = headers.get("paypal-transmission-id") or headers.get(
        "PAYPAL-TRANSMISSION-ID"
    )
    transmission_time = headers.get("paypal-transmission-time") or headers.get(
        "PAYPAL-TRANSMISSION-TIME"
    )
    transmission_sig = headers.get("paypal-transmission-sig") or headers.get(
        "PAYPAL-TRANSMISSION-SIG"
    )
    cert_url = headers.get("paypal-cert-url") or headers.get("PAYPAL-CERT-URL")
    auth_algo = headers.get("paypal-auth-algo") or headers.get("PAYPAL-AUTH-ALGO")

    missing = [
        name
        for name, val in (
            ("PAYPAL-TRANSMISSION-ID", transmission_id),
            ("PAYPAL-TRANSMISSION-TIME", transmission_time),
            ("PAYPAL-TRANSMISSION-SIG", transmission_sig),
            ("PAYPAL-CERT-URL", cert_url),
            ("PAYPAL-AUTH-ALGO", auth_algo),
        )
        if not val
    ]
    if missing:
        raise PayPalWebhookVerificationError(
            f"Missing PayPal webhook headers: {', '.join(missing)}"
        )

    token_url = f"{settings.paypal_base_url.rstrip('/')}/v1/oauth2/token"
    verify_url = (
        f"{settings.paypal_base_url.rstrip('/')}/v1/notifications/verify-webhook-signature"
    )

    async with httpx.AsyncClient(timeout=httpx.Timeout(10.0, connect=5.0)) as client:
        token_resp = await client.post(
            token_url,
            auth=(settings.paypal_client_id, settings.paypal_secret),
            data={"grant_type": "client_credentials"},
        )
        token_resp.raise_for_status()
        access_token = token_resp.json()["access_token"]

        verify_resp = await client.post(
            verify_url,
            headers={
                "Authorization": f"Bearer {access_token}",
                "Content-Type": "application/json",
            },
            json={
                "transmission_id": transmission_id,
                "transmission_time": transmission_time,
                "cert_url": cert_url,
                "auth_algo": auth_algo,
                "transmission_sig": transmission_sig,
                "webhook_id": webhook_id,
                "webhook_event": payload,
            },
        )
        verify_resp.raise_for_status()
        result = verify_resp.json()

    status = (result.get("verification_status") or "").upper()
    if status != "SUCCESS":
        logger.warning(
            "PayPal webhook signature verification failed status=%s body_len=%s",
            status,
            len(body),
        )
        raise PayPalWebhookVerificationError(
            f"Webhook signature verification failed: {status or 'unknown'}"
        )
