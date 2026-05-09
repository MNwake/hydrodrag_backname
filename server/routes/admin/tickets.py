from fastapi import APIRouter, Depends, HTTPException, status

from core.controllers.ticket_controller import TicketController
from core.models.spectator_ticket import SpectatorTicket
from server.base_models.tickets import (
    AdminCreateSpectatorTicketRequest,
    AdminCreateSpectatorTicketResponse,
    ResendTicketEmailRequest,
    ResendTicketEmailResponse,
    SpectatorTicketBase,
)
from utils.dependencies import require_admin_key, settings
from utils.email_service import EmailService

router = APIRouter(prefix="/tickets", tags=["Tickets"],
                   dependencies=[Depends(require_admin_key)])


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
):
    qs = SpectatorTicket.objects()

    if event_id:
        qs = qs.filter(event=event_id)

    if used is not None:
        qs = qs.filter(is_used=used)

    return [SpectatorTicketBase.from_mongo(t) for t in qs.order_by("-created_at")]


@router.post("/create", response_model=AdminCreateSpectatorTicketResponse)
async def create_complimentary_ticket(payload: AdminCreateSpectatorTicketRequest):
    """Create complimentary spectator tickets (no PayPal checkout)."""
    created = TicketController.create_admin_complimentary_tickets(
        ticket_type=payload.ticket_type,
        quantity=payload.quantity,
        purchaser_name=payload.purchaser_name,
        purchaser_phone=payload.purchaser_phone,
        purchaser_email=str(payload.purchaser_email) if payload.purchaser_email else None,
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

