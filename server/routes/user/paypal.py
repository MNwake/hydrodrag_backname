import json
import logging

from fastapi import APIRouter, Request, HTTPException, Depends
from starlette import status

from core.controllers.registration_controller import EventRegistrationController
from core.models.event import Event
from core.models.hydrodrags import HydroDragsConfig
from core.models.paypal import PayPalCheckout
from core.models.pwc import PWC
from core.models.racer import Racer
from core.models.spectator_ticket import SpectatorTicket
from server.base_models.paypal import CheckoutCreateRequest, CheckoutCaptureRequest, SpectatorCheckoutCreateRequest
from utils.dependencies import get_current_racer, settings
from utils.email_service import EmailService
from utils.paypal_service import PayPalService
from utils import utcnow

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


@router.post("/webhook", status_code=status.HTTP_200_OK)
async def paypal_webhook(request: Request):
    body = await request.body()

    if not body:
        logger.warning("PayPal webhook empty body")
        return {"status": "ok"}

    try:
        payload = json.loads(body)
    except json.JSONDecodeError:
        logger.warning("PayPal webhook non-JSON payload")
        logger.debug(
            "PayPal webhook raw truncated: %s",
            body.decode(errors="ignore")[:500],
        )
        return {"status": "ok"}

    if not isinstance(payload, dict):
        logger.warning(
            "PayPal webhook JSON root is not an object type=%s",
            type(payload).__name__,
        )
        return {"status": "ok"}

    logger.info("PayPal webhook received %s", _paypal_webhook_summary(payload))
    logger.debug(
        "PayPal webhook payload truncated: %s",
        json.dumps(payload, default=str)[:_TRUNC],
    )

    # TODO: verify signature + process event later

    return {"status": "ok"}


@router.post("/events/{event_id}/checkout/create")
async def create_checkout(
    event_id: str,
    payload: CheckoutCreateRequest,
    racer: Racer = Depends(get_current_racer),
):
    event = Event.objects(id=event_id).first()
    if not event:
        raise HTTPException(404, "Event not found")

    if not payload.class_entries:
        raise HTTPException(400, "No class entries provided")

    controller = EventRegistrationController(event=event)
    paypal = PayPalService()

    result = await controller.create_paypal_checkout(
        racer=racer,
        class_entries_map={c.class_key: c.pwc_id for c in payload.class_entries},  # 🔥 FIX
        spectator_single_day_passes=payload.spectator_single_day_passes,
        spectator_weekend_passes=payload.spectator_weekend_passes,
        purchase_ihra_membership=payload.purchase_ihra_membership,
        promo_code=payload.promo_code,
        paypal_service=paypal,
        return_url=f"{settings.api_base_url}/paypal/return",
        cancel_url=f"{settings.api_base_url}/paypal/cancel",
    )

    return result

@router.post("/events/{event_id}/checkout/capture")
async def capture_checkout(
    event_id: str,
    payload: CheckoutCaptureRequest,
    racer: Racer = Depends(get_current_racer),
):
    event = Event.objects(id=event_id).first()
    if not event:
        raise HTTPException(404, "Event not found")

    controller = EventRegistrationController(event=event)
    paypal = PayPalService()

    result = await controller.capture_paypal_checkout(
        racer=racer,
        paypal_order_id=payload.paypal_order_id,
        paypal_service=paypal,
    )

    return result


@router.post("/spectator-checkout/create")
async def create_spectator_checkout(
    payload: SpectatorCheckoutCreateRequest,
):
    config = HydroDragsConfig.get()

    total = 0.0
    if payload.spectator_single_day_passes:
        total += (
            payload.spectator_single_day_passes
            * float(config.spectator_single_day_price)
        )
    if payload.spectator_weekend_passes:
        total += (
            payload.spectator_weekend_passes
            * float(config.spectator_weekend_price)
        )
    total = round(total, 2)
    if total <= 0:
        raise HTTPException(
            status_code=400,
            detail="No spectator tickets selected",
        )

    paypal_service = PayPalService()
    order = await paypal_service.create_order(
        amount=total,
        return_url=f"{settings.api_base_url}/paypal/success",
        cancel_url=f"{settings.api_base_url}/paypal/cancel",
        metadata={"type": "spectator"},
    )

    approval_url = next(
        link["href"]
        for link in order["links"]
        if link["rel"] == "approve"
    )

    checkout = PayPalCheckout(
        paypal_order_id=order["id"],
        purchaser_name=payload.purchaser_name,
        purchaser_phone=payload.purchaser_phone,
        purchaser_email=payload.purchaser_email,
        billing_zip=payload.purchaser_zip,
        spectator_single_day_passes=payload.spectator_single_day_passes,
        spectator_weekend_passes=payload.spectator_weekend_passes,
        total_amount=total,
        is_captured=False,
    )
    checkout.save()

    return {
        "paypal_order_id": order["id"],
        "approval_url": approval_url,
        "amount": total,
    }


@router.post("/spectator-checkout/capture")
async def capture_spectator_checkout(
    payload: CheckoutCaptureRequest,
):
    checkout = PayPalCheckout.objects(
        paypal_order_id=payload.paypal_order_id
    ).first()

    if not checkout:
        raise HTTPException(404, "Checkout not found")

    if checkout.is_captured:
        existing_tickets = list(SpectatorTicket.objects(payment=checkout))
        return {
            "status": "already_captured",
            "tickets": [
                {
                    "ticket_code": t.ticket_code,
                    "ticket_type": t.ticket_type,
                }
                for t in existing_tickets
            ],
        }

    # Cross-worker capture lock to reduce double-processing risk under retries.
    locked_checkout = PayPalCheckout.objects(
        id=checkout.id,
        is_captured=False,
        capture_processing__ne=True,
    ).modify(
        new=True,
        set__capture_processing=True,
    )
    if not locked_checkout:
        refreshed = PayPalCheckout.objects(id=checkout.id).first()
        if refreshed and refreshed.is_captured:
            existing_tickets = list(SpectatorTicket.objects(payment=refreshed))
            return {
                "status": "already_captured",
                "tickets": [
                    {
                        "ticket_code": t.ticket_code,
                        "ticket_type": t.ticket_type,
                    }
                    for t in existing_tickets
                ],
            }
        raise HTTPException(
            status_code=409,
            detail="Checkout is currently being processed",
        )

    checkout = locked_checkout
    try:
        paypal = PayPalService()
        await paypal.capture_order(order_id=payload.paypal_order_id)

        single_day_existing = SpectatorTicket.objects(
            payment=checkout,
            ticket_type="single_day",
        ).count()
        weekend_existing = SpectatorTicket.objects(
            payment=checkout,
            ticket_type="weekend",
        ).count()

        tickets = []

        single_day_to_create = max(
            0, int(checkout.spectator_single_day_passes or 0) - int(single_day_existing)
        )
        weekend_to_create = max(
            0, int(checkout.spectator_weekend_passes or 0) - int(weekend_existing)
        )

        for _ in range(single_day_to_create):
            tickets.append(
                SpectatorTicket(
                    purchaser_name=checkout.purchaser_name,
                    purchaser_phone=checkout.purchaser_phone,
                    ticket_type="single_day",
                    payment=checkout,
                ).save()
            )

        for _ in range(weekend_to_create):
            tickets.append(
                SpectatorTicket(
                    purchaser_name=checkout.purchaser_name,
                    purchaser_phone=checkout.purchaser_phone,
                    ticket_type="weekend",
                    payment=checkout,
                ).save()
            )

        checkout.is_captured = True
        checkout.captured_at = utcnow()
        checkout.save()

        # Return all ticket codes tied to this payment, including any that existed from a retry.
        all_tickets = list(SpectatorTicket.objects(payment=checkout))

        # Receipt delivery failures should not roll back successful captures.
        if checkout.purchaser_email:
            email = EmailService(settings)
            try:
                await email.send_purchase_receipt(
                    to_email=checkout.purchaser_email,
                    purchaser_name=checkout.purchaser_name,
                    paypal_order_id=checkout.paypal_order_id,
                    amount=(
                        checkout.spectator_single_day_passes
                        * float(HydroDragsConfig.get().spectator_single_day_price)
                        + checkout.spectator_weekend_passes
                        * float(HydroDragsConfig.get().spectator_weekend_price)
                    ),
                    tickets=[
                        {
                            "ticket_code": t.ticket_code,
                            "ticket_type": t.ticket_type,
                        }
                        for t in all_tickets
                    ],
                )
            except Exception as exc:
                logger.warning(
                    "Spectator receipt email failed order=%s error=%s",
                    checkout.paypal_order_id,
                    exc,
                )

        return {
            "status": "captured",
            "tickets": [
                {
                    "ticket_code": t.ticket_code,
                    "ticket_type": t.ticket_type,
                }
                for t in all_tickets
            ],
        }
    finally:
        PayPalCheckout.objects(id=checkout.id).update(
            set__capture_processing=False,
        )