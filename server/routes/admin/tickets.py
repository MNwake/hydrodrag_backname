from fastapi import APIRouter, Depends, HTTPException, Query, status
from mongoengine import Q
from pydantic import BaseModel, EmailStr, Field

from core.constants.paypal import PAYPAL_PENDING_APPROVAL_WINDOW
from core.controllers.ticket_controller import TicketController
from core.models.paypal import PayPalCheckout
from core.models.spectator_ticket import SpectatorTicket
from core.services.paypal_admin_capture_service import admin_capture_checkout
from core.services.paypal_checkout_reconciliation_service import (
    is_actionable_pending_checkout,
)
from core.services.spectator_checkout_service import SpectatorCheckoutService
from core.services.ticket_attendee import read_attendee_category
from core.models.event import Event
from server.base_models.tickets import (
    AdminCreateSpectatorTicketRequest,
    AdminCreateSpectatorTicketResponse,
    AdminUpdateTicketCategoryRequest,
    ResendTicketEmailRequest,
    ResendTicketEmailResponse,
    SpectatorTicketBase,
)
from utils.dependencies import require_admin_key, settings
from utils.email_service import EmailService
from utils import utcnow
from utils.paypal_service import PayPalService

router = APIRouter(prefix="/tickets", tags=["Tickets"],
                   dependencies=[Depends(require_admin_key)])


class SpectatorPayPalCheckoutCreate(BaseModel):
    purchaser_name: str = Field(min_length=1)
    purchaser_phone: str | None = None
    purchaser_email: EmailStr | None = None
    spectator_single_day_passes: int = Field(default=0, ge=0, le=50)
    spectator_weekend_passes: int = Field(default=0, ge=0, le=50)
    event_id: str | None = None
    attendee_category: str = "spectator"


class SpectatorPayPalCheckoutResponse(BaseModel):
    paypal_order_id: str
    approval_url: str
    amount: float


class SpectatorPayPalCaptureRequest(BaseModel):
    paypal_order_id: str = Field(min_length=1)
    send_email: bool = True
    staff_verified: bool = False


class SpectatorPayPalCaptureResponse(BaseModel):
    status: str
    tickets: list[dict]
    email_sent: bool = False
    email_error: str | None = None


class SpectatorPayPalPendingRead(BaseModel):
    paypal_order_id: str
    purchaser_name: str | None
    purchaser_email: str | None = None
    spectator_single_day_passes: int
    spectator_weekend_passes: int
    amount: float
    created_at: str | None
    source: str = "admin"  # "mobile" | "admin"


@router.post("/paypal/checkout/create", response_model=SpectatorPayPalCheckoutResponse)
async def create_spectator_paypal_checkout(payload: SpectatorPayPalCheckoutCreate):
    try:
        return await SpectatorCheckoutService.create_checkout(
            checkout_type="spectator_admin",
            purchaser_name=payload.purchaser_name,
            purchaser_phone=payload.purchaser_phone,
            purchaser_email=str(payload.purchaser_email) if payload.purchaser_email else None,
            spectator_single_day_passes=payload.spectator_single_day_passes,
            spectator_weekend_passes=payload.spectator_weekend_passes,
            event_id=payload.event_id,
            attendee_category=payload.attendee_category,
            return_url=f"{settings.api_base_url}/paypal/success",
            cancel_url=f"{settings.api_base_url}/paypal/cancel",
            paypal_service=PayPalService(),
        )
    except ValueError as exc:
        msg = str(exc)
        if msg == "Event not found":
            raise HTTPException(404, msg) from exc
        raise HTTPException(400, msg) from exc


@router.get("/paypal/pending", response_model=list[SpectatorPayPalPendingRead])
async def list_pending_spectator_checkouts(event_id: str | None = Query(None)):
    qs = PayPalCheckout.objects(
        checkout_type__in=["spectator", "spectator_admin"],
        is_captured=False,
        created_at__gte=utcnow() - PAYPAL_PENDING_APPROVAL_WINDOW,
    )
    # Mobile spectator sales often have event=null; include those when filtering by event.
    if event_id:
        qs = qs.filter(Q(event=event_id) | Q(event=None))
    rows = []
    for c in qs.order_by("-created_at"):
        if not is_actionable_pending_checkout(c):
            continue
        ct = getattr(c, "checkout_type", None) or ""
        rows.append(
            SpectatorPayPalPendingRead(
                paypal_order_id=c.paypal_order_id,
                purchaser_name=c.purchaser_name,
                purchaser_email=getattr(c, "purchaser_email", None),
                spectator_single_day_passes=int(c.spectator_single_day_passes or 0),
                spectator_weekend_passes=int(c.spectator_weekend_passes or 0),
                amount=float(c.total_amount or 0),
                created_at=c.created_at.isoformat() if c.created_at else None,
                source="mobile" if ct == "spectator" else "admin",
            )
        )
    return rows


@router.post("/paypal/checkout/capture", response_model=SpectatorPayPalCaptureResponse)
async def capture_spectator_paypal_checkout(payload: SpectatorPayPalCaptureRequest):
    try:
        result = await admin_capture_checkout(
            paypal_order_id=payload.paypal_order_id,
            send_email=payload.send_email,
            staff_verified=payload.staff_verified,
            paypal_service=PayPalService(),
            email_service=EmailService(settings),
        )
    except ValueError as exc:
        msg = str(exc)
        if msg == "Checkout not found":
            raise HTTPException(404, msg) from exc
        if msg == "Checkout is currently being processed":
            raise HTTPException(409, msg) from exc
        raise HTTPException(400, msg) from exc

    return SpectatorPayPalCaptureResponse(
        status=result.get("status", "captured"),
        tickets=result.get("tickets", []),
        email_sent=bool(result.get("email_sent")),
        email_error=result.get("email_error"),
    )


@router.post("/scan")
async def scan_ticket(ticket_code: str):
    result = TicketController.scan_ticket(ticket_code)

    if not result["success"]:
        return result

    return {
        "success": True,
        "ticket": SpectatorTicketBase.from_mongo(result["ticket"]),
    }


@router.post("/undo-scan")
async def undo_scan_ticket(ticket_code: str):
    result = TicketController.undo_scan(ticket_code)

    if not result["success"]:
        return result

    return {
        "success": True,
        "ticket": SpectatorTicketBase.from_mongo(result["ticket"]),
    }

@router.get("", response_model=list[SpectatorTicketBase])
async def get_all_tickets(
    event_id: str | None = None,
    used: bool | None = None,
    attendee_category: str | None = None,
):
    qs = SpectatorTicket.objects()

    if event_id:
        qs = qs.filter(event=event_id)

    if used is not None:
        qs = qs.filter(is_used=used)

    if attendee_category:
        qs = qs.filter(attendee_category=attendee_category.strip().lower())

    return [SpectatorTicketBase.from_mongo(t) for t in qs.order_by("-created_at")]


@router.post("/create", response_model=AdminCreateSpectatorTicketResponse)
async def create_complimentary_ticket(payload: AdminCreateSpectatorTicketRequest):
    """Create complimentary tickets (no PayPal checkout). Category is admin-only."""
    event = None
    if payload.event_id:
        event = Event.objects(id=payload.event_id).first()
        if not event:
            raise HTTPException(status_code=404, detail="Event not found")

    created = TicketController.create_admin_complimentary_tickets(
        ticket_type=payload.ticket_type,
        quantity=payload.quantity,
        purchaser_name=payload.purchaser_name,
        purchaser_phone=payload.purchaser_phone,
        purchaser_email=str(payload.purchaser_email) if payload.purchaser_email else None,
        attendee_category=payload.attendee_category,
        event=event,
    )

    email_sent = False
    email_error: str | None = None
    if payload.send_email and payload.purchaser_email:
        email = EmailService(settings)
        try:
            await email.send_admin_issued_spectator_tickets(
                to_email=payload.purchaser_email,
                purchaser_name=payload.purchaser_name,
                tickets=[
                    {
                        "ticket_code": t.ticket_code,
                        "ticket_type": t.ticket_type,
                        "attendee_category": read_attendee_category(t),
                    }
                    for t in created
                ],
            )
            email_sent = True
        except Exception as exc:
            email_error = str(exc)

    return AdminCreateSpectatorTicketResponse(
        tickets=[SpectatorTicketBase.from_mongo(t) for t in created],
        email_sent=email_sent,
        email_error=email_error,
    )


@router.post("/resend-email", response_model=ResendTicketEmailResponse)
async def resend_ticket_email(payload: ResendTicketEmailRequest):
    """Resend QR ticket images to the purchaser (or an explicit to_email)."""
    code = payload.ticket_code.strip()
    ticket = SpectatorTicket.objects(ticket_code=code).first()
    if not ticket:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Ticket not found")

    to = str(payload.to_email) if payload.to_email else TicketController.resolve_spectator_ticket_recipient_email(ticket)
    if not to:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="No email on file for this ticket; add to_email in the request body.",
        )

    email = EmailService(settings)
    try:
        await email.send_admin_issued_spectator_tickets(
            to_email=to,
            purchaser_name=ticket.purchaser_name,
            tickets=[
                {
                    "ticket_code": ticket.ticket_code,
                    "ticket_type": ticket.ticket_type,
                    "attendee_category": read_attendee_category(ticket),
                }
            ],
            for_resend=True,
        )
    except Exception as exc:
        return ResendTicketEmailResponse(
            email_sent=False,
            to_email=to,
            email_error=str(exc),
        )

    return ResendTicketEmailResponse(email_sent=True, to_email=to)


@router.patch(
    "/{ticket_id}/category",
    response_model=SpectatorTicketBase,
)
async def update_ticket_category(
    ticket_id: str,
    payload: AdminUpdateTicketCategoryRequest,
):
    """Admin-only: change vendor/sponsor/vip/spectator on an existing ticket."""
    ticket = SpectatorTicket.objects(id=ticket_id).first()
    if not ticket:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Ticket not found")

    updated = TicketController.update_admin_attendee_category(
        ticket, payload.attendee_category
    )
    return SpectatorTicketBase.from_mongo(updated)

