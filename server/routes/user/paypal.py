import json
import logging

from fastapi import APIRouter, HTTPException, Request
from starlette import status

from core.services.paypal_webhook_service import process_paypal_webhook
from core.services.paypal_webhook_verification import (
    PayPalWebhookVerificationError,
    verify_paypal_webhook_signature,
)

router = APIRouter(prefix="/paypal", tags=["Payments"])
logger = logging.getLogger(__name__)

_TRUNC = 2000


def _paypal_webhook_summary(payload: dict) -> str:
    resource = payload.get("resource")
    resource_type = None
    resource_id = None
    if isinstance(resource, dict):
        resource_type = resource.get("type") or resource.get("resource_type")
        resource_id = resource.get("id")
    summary_id = payload.get("id")
    return (
        f"event_type={payload.get('event_type')} summary_id={summary_id} "
        f"resource_type={resource_type} resource_id={resource_id}"
    )


def _normalized_headers(request: Request) -> dict[str, str]:
    return {k.lower(): v for k, v in request.headers.items()}


@router.post("/webhook", status_code=status.HTTP_200_OK)
async def paypal_webhook(request: Request):
    body = await request.body()

    if not body:
        logger.warning("PayPal webhook empty body")
        raise HTTPException(status_code=400, detail="Empty webhook body")

    try:
        payload = json.loads(body)
    except json.JSONDecodeError as exc:
        logger.warning("PayPal webhook non-JSON payload")
        raise HTTPException(status_code=400, detail="Invalid JSON payload") from exc

    if not isinstance(payload, dict):
        logger.warning(
            "PayPal webhook JSON root is not an object type=%s",
            type(payload).__name__,
        )
        raise HTTPException(status_code=400, detail="Invalid webhook payload")

    headers = _normalized_headers(request)

    try:
        await verify_paypal_webhook_signature(
            headers=headers,
            body=body,
            payload=payload,
        )
    except PayPalWebhookVerificationError as exc:
        logger.warning("PayPal webhook rejected: %s", exc)
        raise HTTPException(status_code=401, detail=str(exc)) from exc

    logger.info("PayPal webhook received %s", _paypal_webhook_summary(payload))
    logger.debug(
        "PayPal webhook payload truncated: %s",
        json.dumps(payload, default=str)[:_TRUNC],
    )

    outcome = await process_paypal_webhook(payload)
    if outcome.get("handled"):
        logger.info("PayPal webhook processed: %s", outcome)
    elif outcome.get("reason") not in ("ignored_event_type", "checkout_not_found"):
        logger.warning("PayPal webhook not finalized: %s", outcome)

    return {"status": "ok"}
