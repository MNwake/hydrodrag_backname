from core.models.spectator_ticket import SpectatorTicket
from core.models.event import Event
from core.models.racer import Racer
from core.models.paypal import PayPalCheckout
from core.services.ticket_attendee import (
    category_for_mobile_ticket,
    normalize_admin_attendee_category,
)


class TicketController:

    def __init__(self, ticket: SpectatorTicket | None = None):
        self.ticket = ticket

    @classmethod
    def create_spectator_tickets(
        cls,
        *,
        event: Event,
        quantity: int,
        ticket_type: str,
        purchaser_name: str,
        purchaser_phone: str,
        racer: Racer | None = None,
        payment: PayPalCheckout | None = None,
        purchaser_email: str | None = None,
    ) -> list[str]:
        """Mobile/racer checkout path — always spectator category (model default)."""
        created = []

        for _ in range(quantity):
            ticket = SpectatorTicket(
                event=event,
                racer=racer,
                payment=payment,
                purchaser_name=purchaser_name,
                purchaser_phone=purchaser_phone or "",
                purchaser_email=purchaser_email,
                ticket_type=ticket_type,
                attendee_category=category_for_mobile_ticket(),
            )
            ticket.save()
            created.append(ticket.ticket_code)

        return created

    @classmethod
    def create_admin_complimentary_tickets(
        cls,
        *,
        ticket_type: str,
        quantity: int,
        purchaser_name: str,
        purchaser_phone: str | None = None,
        purchaser_email: str | None = None,
        attendee_category: str | None = None,
        event: Event | None = None,
    ) -> list[SpectatorTicket]:
        """Admin-only tickets; attendee_category may be vendor/sponsor/vip."""
        name = purchaser_name.strip()
        phone = (purchaser_phone or "").strip()
        email = (purchaser_email or "").strip() or None
        category = normalize_admin_attendee_category(attendee_category)
        created: list[SpectatorTicket] = []
        for _ in range(quantity):
            ticket = SpectatorTicket(
                event=event,
                racer=None,
                payment=None,
                purchaser_name=name,
                purchaser_phone=phone,
                purchaser_email=email,
                ticket_type=ticket_type,
                attendee_category=category,
            )
            ticket.save()
            created.append(ticket)
        return created

    @staticmethod
    def update_admin_attendee_category(
        ticket: SpectatorTicket, attendee_category: str
    ) -> SpectatorTicket:
        """Admin-only: change vendor/sponsor/vip/spectator on an existing ticket."""
        ticket.attendee_category = normalize_admin_attendee_category(attendee_category)
        ticket.save()
        return ticket

    @staticmethod
    def resolve_spectator_ticket_recipient_email(ticket: SpectatorTicket) -> str | None:
        """Email for receipts/resend: ticket record, linked PayPal checkout, or racer."""
        raw = getattr(ticket, "purchaser_email", None)
        if raw and str(raw).strip():
            return str(raw).strip()
        payment = getattr(ticket, "payment", None)
        if payment is not None:
            pe = getattr(payment, "purchaser_email", None)
            if pe and str(pe).strip():
                return str(pe).strip()
        racer = getattr(ticket, "racer", None)
        if racer is not None:
            em = getattr(racer, "email", None)
            if em and str(em).strip():
                return str(em).strip()
        return None

    @staticmethod
    def scan_ticket(ticket_code: str) -> dict:
        ticket = SpectatorTicket.objects(ticket_code=ticket_code).first()

        if not ticket:
            return {
                "success": False,
                "error": "Invalid ticket code",
            }

        if ticket.is_used:
            return {
                "success": False,
                "error": "Ticket already used",
                "used_at": ticket.used_at,
            }

        ticket.mark_used()

        return {
            "success": True,
            "ticket": ticket,
        }

    @staticmethod
    def undo_scan(ticket_code: str) -> dict:
        ticket = SpectatorTicket.objects(ticket_code=ticket_code).first()

        if not ticket:
            return {
                "success": False,
                "error": "Invalid ticket code",
            }

        if not ticket.is_used:
            return {
                "success": False,
                "error": "Ticket has not been scanned",
            }

        ticket.is_used = False
        ticket.used_at = None
        ticket.save()

        return {
            "success": True,
            "ticket": ticket,
        }