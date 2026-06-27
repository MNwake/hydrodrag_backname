"""Racer registration QR code generation and email delivery."""

from __future__ import annotations

import logging
import uuid
from typing import Any

from core.config.settings import Settings
from core.services.waiver_service import registration_is_eligible
from utils import utcnow
from utils.email_service import EmailService

logger = logging.getLogger(__name__)


def ensure_qr_code(reg: Any) -> str:
    code = getattr(reg, "qr_code", None)
    if code and str(code).strip():
        return str(code).strip()
    new_code = uuid.uuid4().hex
    reg.qr_code = new_code
    reg.save()
    return new_code


def regenerate_qr_code(reg: Any) -> str:
    reg.qr_code = uuid.uuid4().hex
    reg.qr_sent_at = None
    reg.save()
    return reg.qr_code


async def send_racer_qr_email(
    reg: Any,
    *,
    settings: Settings,
    for_resend: bool = False,
) -> bool:
    if not registration_is_eligible(reg):
        logger.warning(
            "Skipping QR email — registration not eligible reg=%s",
            getattr(reg, "id", ""),
        )
        return False
    racer = getattr(reg, "racer", None)
    if not racer or not getattr(racer, "email", None):
        return False
    ensure_qr_code(reg)
    event = getattr(reg, "event", None)
    email = EmailService(settings)
    try:
        await email.send_racer_registration_qr(
            to_email=racer.email,
            racer_name=getattr(racer, "full_name", None) or racer.email,
            event_name=getattr(event, "name", "HydroDrags Event") if event else "HydroDrags Event",
            class_name=getattr(reg, "class_name", ""),
            qr_code=reg.qr_code,
            for_resend=for_resend,
        )
        reg.qr_sent_at = utcnow()
        reg.save()
        return True
    except Exception as exc:
        logger.warning("Racer QR email failed reg=%s: %s", getattr(reg, "id", ""), exc)
        return False
