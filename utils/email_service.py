# core/services/email.py
import io
import smtplib
from email.message import EmailMessage
from email.utils import formatdate, make_msgid
import qrcode
from PIL import ImageFont, Image, ImageDraw
from pydantic import EmailStr
from core.config.settings import Settings


class EmailService:
    def __init__(self, settings: Settings):
        self._host = settings.smtp_host
        self._port = settings.smtp_port
        self._username = settings.smtp_username
        self._password = settings.smtp_password
        self._from_email = settings.smtp_from_email
        self._from_name = "HydroDrags"

    # ======================================================
    # Internal Send Helper
    # ======================================================

    def _send(self, msg: EmailMessage):
        with smtplib.SMTP(self._host, self._port) as server:
            server.starttls()
            server.login(self._username, self._password)
            server.send_message(msg)

    # ======================================================
    # QR Ticket Generator
    # ======================================================

    def _category_display(self, attendee_category: str | None) -> str:
        labels = {
            "spectator": "Spectator Pass",
            "vendor": "Vendor Pass",
            "sponsor": "Sponsor Pass",
            "vip": "VIP Pass",
        }
        return labels.get((attendee_category or "spectator").lower(), "Pass")

    def _generate_ticket_image(
        self,
        *,
        ticket_code: str,
        ticket_type: str,
        purchaser_name: str,
        attendee_category: str | None = None,
    ) -> bytes:
        """
        Generates a styled PNG ticket with embedded QR code.
        Returns image bytes.
        """

        width = 800
        height = 450

        # Create base image (dark theme like app)
        img = Image.new("RGB", (width, height), "#111111")
        draw = ImageDraw.Draw(img)

        # Try default fonts (safe on server)
        try:
            title_font = ImageFont.truetype("arial.ttf", 50)
            body_font = ImageFont.truetype("arial.ttf", 28)
        except:
            title_font = ImageFont.load_default()
            body_font = ImageFont.load_default()

        # Header
        draw.text((40, 40), "HydroDrags", fill="#FFFFFF", font=title_font)
        type_label = self._category_display(attendee_category)
        if ticket_type:
            type_label = f"{type_label} — {ticket_type.replace('_', ' ').title()}"
        draw.text((40, 120), type_label, fill="#00E0B8", font=body_font)

        # Purchaser
        draw.text((40, 170), f"Name: {purchaser_name}", fill="#CCCCCC", font=body_font)

        # Ticket Code
        draw.text((40, 220), f"Ticket Code:", fill="#AAAAAA", font=body_font)
        draw.text((40, 260), ticket_code, fill="#FFFFFF", font=body_font)

        # Generate QR
        qr = qrcode.QRCode(
            version=None,
            box_size=8,
            border=2,
        )
        qr.add_data(ticket_code)
        qr.make(fit=True)

        qr_img = qr.make_image(fill_color="black", back_color="white").convert("RGB")

        qr_size = 300
        qr_img = qr_img.resize((qr_size, qr_size))

        img.paste(qr_img, (width - qr_size - 40, 100))

        # Footer
        draw.text((40, height - 50), "Valid for event entry", fill="#777777", font=body_font)

        # Convert to bytes
        buffer = io.BytesIO()
        img.save(buffer, format="PNG")
        buffer.seek(0)

        return buffer.read()

    # ======================================================
    # PURCHASE RECEIPT EMAIL
    # ======================================================

    async def send_purchase_receipt(
        self,
        *,
        to_email: EmailStr,
        purchaser_name: str,
        paypal_order_id: str,
        amount: float,
        tickets: list[dict],
    ) -> None:

        msg = EmailMessage()

        msg["From"] = f"{self._from_name} <{self._from_email}>"
        msg["To"] = to_email
        msg["Reply-To"] = self._from_email
        msg["Subject"] = "HydroDrags Order Confirmation"
        msg["Date"] = formatdate(localtime=True)
        msg["Message-ID"] = make_msgid()

        # -------------------------
        # Plain Text
        # -------------------------

        msg.set_content(
            f"""
Hello {purchaser_name},

Your HydroDrags order is confirmed.

Order ID: {paypal_order_id}
Total Paid: ${amount:.2f}

Your tickets are attached to this email.

Please bring your QR code to the event.

— HydroDrags
"""
        )

        # -------------------------
        # HTML
        # -------------------------

        html = f"""
<html>
<body style="font-family:Arial;background:#f2f2f2;padding:20px;">
<div style="background:#ffffff;padding:25px;border-radius:8px;max-width:600px;margin:auto;">
<h2>HydroDrags Order Confirmed</h2>
<p>Hello {purchaser_name},</p>
<p>Your order has been successfully processed.</p>

<p><strong>Order ID:</strong> {paypal_order_id}</p>
<p><strong>Total Paid:</strong> ${amount:.2f}</p>

<p>Your tickets are attached below as QR code passes.</p>

<p>We look forward to seeing you at the event.</p>

<hr>
<p style="font-size:12px;color:#777;">© HydroDrags</p>
</div>
</body>
</html>
"""

        msg.add_alternative(html, subtype="html")

        # -------------------------
        # Attach Ticket Images
        # -------------------------

        for t in tickets:
            image_bytes = self._generate_ticket_image(
                ticket_code=t["ticket_code"],
                ticket_type=t["ticket_type"],
                purchaser_name=purchaser_name,
            )

            msg.add_attachment(
                image_bytes,
                maintype="image",
                subtype="png",
                filename=f"HydroDrags-Ticket-{t['ticket_code']}.png",
            )

        self._send(msg)

    async def send_admin_issued_spectator_tickets(
        self,
        *,
        to_email: EmailStr,
        purchaser_name: str,
        tickets: list[dict],
        for_resend: bool = False,
    ) -> None:
        """Email QR attachments for staff-issued passes or admin resend of any ticket."""
        msg = EmailMessage()

        msg["From"] = f"{self._from_name} <{self._from_email}>"
        msg["To"] = to_email
        msg["Reply-To"] = self._from_email
        msg["Subject"] = (
            "Your HydroDrags spectator ticket(s) (resent)"
            if for_resend
            else "Your HydroDrags spectator ticket(s)"
        )
        msg["Date"] = formatdate(localtime=True)
        msg["Message-ID"] = make_msgid()

        if for_resend:
            intro = (
                "We're resending your spectator ticket QR code(s) below. "
                "If you already have them, you can ignore this message."
            )
        else:
            intro = (
                "Your spectator ticket QR code(s) are attached below."
            )

        msg.set_content(
            f"""
Hello {purchaser_name},

{intro}

Your tickets are attached to this email.

Please bring your QR code to the event.

— HydroDrags
"""
        )

        html = f"""
<html>
<body style="font-family:Arial;background:#f2f2f2;padding:20px;">
<div style="background:#ffffff;padding:25px;border-radius:8px;max-width:600px;margin:auto;">
<h2>Your HydroDrags spectator ticket(s)</h2>
<p>Hello {purchaser_name},</p>
<p>{intro}</p>
<p>Your tickets are attached below as QR code passes.</p>
<p>We look forward to seeing you at the event.</p>
<hr>
<p style="font-size:12px;color:#777;">© HydroDrags</p>
</div>
</body>
</html>
"""

        msg.add_alternative(html, subtype="html")

        for t in tickets:
            image_bytes = self._generate_ticket_image(
                ticket_code=t["ticket_code"],
                ticket_type=t["ticket_type"],
                purchaser_name=purchaser_name,
                attendee_category=t.get("attendee_category"),
            )

            msg.add_attachment(
                image_bytes,
                maintype="image",
                subtype="png",
                filename=f"HydroDrags-Ticket-{t['ticket_code']}.png",
            )

        self._send(msg)

    async def send_racer_registration_qr(
        self,
        *,
        to_email: EmailStr,
        racer_name: str,
        event_name: str,
        class_name: str,
        qr_code: str,
        for_resend: bool = False,
    ) -> None:
        msg = EmailMessage()
        msg["From"] = f"{self._from_name} <{self._from_email}>"
        msg["To"] = to_email
        msg["Reply-To"] = self._from_email
        msg["Subject"] = (
            "Your HydroDrags racer QR code (resent)"
            if for_resend
            else "Your HydroDrags racer registration QR code"
        )
        msg["Date"] = formatdate(localtime=True)
        msg["Message-ID"] = make_msgid()

        intro = (
            "We're resending your racer check-in QR code below."
            if for_resend
            else "Your racer registration is confirmed. Your check-in QR code is attached."
        )
        msg.set_content(
            f"""
Hello {racer_name},

{intro}

Event: {event_name}
Class: {class_name}
QR code: {qr_code}

Please bring this QR code to the event.

— HydroDrags
"""
        )

        qr = qrcode.QRCode(version=None, box_size=8, border=2)
        qr.add_data(qr_code)
        qr.make(fit=True)
        qr_img = qr.make_image(fill_color="black", back_color="white")
        buffer = io.BytesIO()
        qr_img.save(buffer, format="PNG")
        buffer.seek(0)

        msg.add_attachment(
            buffer.read(),
            maintype="image",
            subtype="png",
            filename=f"HydroDrags-Racer-{qr_code[:8]}.png",
        )
        self._send(msg)

    # ======================================================
    # AUTH CODE EMAIL
    # ======================================================

    async def send_auth_code(self, email: EmailStr, code: str) -> None:
        msg = EmailMessage()

        msg["From"] = f"{self._from_name} <{self._from_email}>"
        msg["To"] = email
        msg["Reply-To"] = self._from_email
        msg["Subject"] = "Your HydroDrags Login Code"
        msg["Date"] = formatdate(localtime=True)
        msg["Message-ID"] = make_msgid()
        msg["List-Unsubscribe"] = f"<mailto:{self._from_email}>"

        msg.set_content(
            f"""
Hello,

Your HydroDrags login code is:

{code}

This code will expire in 10 minutes.

If you did not request this code, you can safely ignore this message.

— HydroDrags
"""
        )

        self._send(msg)
