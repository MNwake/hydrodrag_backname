from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from core.controllers.paypal_controller import PayPalAdminController
from core.services.paypal_admin_capture_service import admin_capture_checkout
from server.base_models.paypal import PayPalCheckoutRead
from utils.dependencies import require_admin_key, settings
from utils.email_service import EmailService
from utils.paypal_service import PayPalService

router = APIRouter(prefix="/paypal", tags=["Admin / PayPal"],
                   dependencies=[Depends(require_admin_key)])


class AdminPayPalCaptureRequest(BaseModel):
    paypal_order_id: str = Field(min_length=1)
    send_email: bool = True
    staff_verified: bool = False


@router.get("/transactions", response_model=list[PayPalCheckoutRead])
async def list_paypal_transactions(
    event_id: str | None = Query(None),
    captured: bool | None = Query(None),
):
    checkouts = PayPalAdminController.list_checkouts(
        event_id=event_id,
        captured=captured,
    )

    return [PayPalCheckoutRead.from_mongo(c) for c in checkouts]


@router.post("/checkout/capture")
async def admin_capture_paypal_checkout(payload: AdminPayPalCaptureRequest):
    """Finalize payment and create tickets/registrations when the app never captured."""
    try:
        return await admin_capture_checkout(
            paypal_order_id=payload.paypal_order_id,
            send_email=payload.send_email,
            staff_verified=payload.staff_verified,
            paypal_service=PayPalService(),
            email_service=EmailService(settings),
            settings=settings,
        )
    except ValueError as exc:
        msg = str(exc)
        if msg == "Checkout not found":
            raise HTTPException(404, msg) from exc
        if msg == "Checkout is currently being processed":
            raise HTTPException(409, msg) from exc
        raise HTTPException(400, msg) from exc