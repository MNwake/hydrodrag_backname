"""Generate printable PDF Evidence Packages for signed waivers."""

from __future__ import annotations

import logging
import re
from html import unescape
from pathlib import Path

from reportlab.lib import colors
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import inch
from reportlab.platypus import Image, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from core.models.signed_waiver import SignedWaiver
from core.services.file_storage_service import FileStorageService

logger = logging.getLogger(__name__)

EXPORT_DIR = Path("exports/waivers")


class WaiverPdfService:
    @classmethod
    def generate(cls, waiver: SignedWaiver, *, verify_hashes: bool = False) -> Path:
        EXPORT_DIR.mkdir(parents=True, exist_ok=True)
        out_path = EXPORT_DIR / f"waiver_{waiver.id}.pdf"

        doc = SimpleDocTemplate(
            str(out_path),
            pagesize=letter,
            rightMargin=0.75 * inch,
            leftMargin=0.75 * inch,
            topMargin=0.75 * inch,
            bottomMargin=0.75 * inch,
        )
        styles = getSampleStyleSheet()
        body_style = ParagraphStyle(
            "WaiverBody",
            parent=styles["Normal"],
            fontSize=10,
            leading=14,
        )
        title_style = ParagraphStyle(
            "WaiverTitle",
            parent=styles["Heading1"],
            fontSize=16,
            spaceAfter=12,
        )

        elements = []
        elements.append(Paragraph("Event Waiver — Evidence Package", title_style))
        elements.append(Paragraph(f"<b>Event:</b> {waiver.event_name}", body_style))
        elements.append(Spacer(1, 0.2 * inch))

        plain = _html_to_paragraphs(waiver.waiver_text)
        for para in plain:
            elements.append(Paragraph(para, body_style))
            elements.append(Spacer(1, 0.1 * inch))

        elements.append(Spacer(1, 0.3 * inch))
        elements.append(Paragraph("<b>Evidence Metadata</b>", styles["Heading2"]))

        meta_rows = [
            ["Signed (UTC)", str(waiver.signed_at_utc)],
            ["Legal Name", waiver.typed_legal_name],
            ["Waiver Version", str(waiver.waiver_version)],
            ["Waiver SHA-256", waiver.waiver_sha256],
            ["Gov ID Type", waiver.government_id_type],
            ["Gov ID Front SHA-256", waiver.government_id_front_sha256],
            ["Selfie SHA-256", waiver.selfie_sha256],
            ["Signature SHA-256", waiver.signature_sha256],
            ["Email", waiver.authenticated_email or ""],
            ["Phone", waiver.authenticated_phone or ""],
            ["IP Address", waiver.ip_address or ""],
            ["Platform", waiver.platform or ""],
            ["OS", waiver.operating_system or ""],
            ["App Version", waiver.app_version or ""],
            ["Build", waiver.build_number or ""],
            ["Device", waiver.device_model or ""],
            ["Locale", waiver.locale or ""],
            ["Timezone", waiver.timezone_name or ""],
            ["TZ Offset (min)", str(waiver.timezone_offset_minutes or "")],
            ["GPS Available", str(waiver.gps_available)],
        ]
        if waiver.government_id_back_sha256:
            meta_rows.append(["Gov ID Back SHA-256", waiver.government_id_back_sha256])

        table = Table(meta_rows, colWidths=[2.2 * inch, 4.5 * inch])
        table.setStyle(
            TableStyle(
                [
                    ("FONTNAME", (0, 0), (-1, -1), "Helvetica"),
                    ("FONTSIZE", (0, 0), (-1, -1), 8),
                    ("VALIGN", (0, 0), (-1, -1), "TOP"),
                    ("GRID", (0, 0), (-1, -1), 0.25, colors.grey),
                ]
            )
        )
        elements.append(table)
        elements.append(Spacer(1, 0.3 * inch))

        cls._embed_image(
            elements,
            waiver.government_id_front_storage_key,
            waiver.government_id_front_sha256,
            label="Government ID (Front)",
            verify_hashes=verify_hashes,
        )
        if waiver.government_id_back_storage_key:
            cls._embed_image(
                elements,
                waiver.government_id_back_storage_key,
                waiver.government_id_back_sha256,
                label="Government ID (Back)",
                verify_hashes=verify_hashes,
            )
        cls._embed_image(
            elements,
            waiver.selfie_photo_storage_key,
            waiver.selfie_sha256,
            label="Selfie",
            verify_hashes=verify_hashes,
        )
        cls._embed_image(
            elements,
            waiver.drawn_signature_storage_key,
            waiver.signature_sha256,
            label="Signature",
            verify_hashes=verify_hashes,
            max_width=3 * inch,
        )

        doc.build(elements)
        return out_path

    @staticmethod
    def _embed_image(
        elements,
        storage_key: str,
        expected_hash: str | None,
        *,
        label: str,
        verify_hashes: bool,
        max_width: float = 4 * inch,
    ) -> None:
        path = FileStorageService.get_path(storage_key)
        if not path.exists():
            logger.warning("Missing evidence file for PDF: %s", storage_key)
            return
        data = path.read_bytes()
        if verify_hashes and expected_hash:
            actual = FileStorageService.sha256(data)
            if actual != expected_hash:
                logger.error(
                    "Hash mismatch for %s: expected %s got %s",
                    label,
                    expected_hash,
                    actual,
                )
        elements.append(Paragraph(f"<b>{label}</b>", getSampleStyleSheet()["Heading3"]))
        img = Image(str(path))
        ratio = max_width / img.drawWidth if img.drawWidth > max_width else 1.0
        img.drawWidth = img.drawWidth * ratio
        img.drawHeight = img.drawHeight * ratio
        elements.append(img)
        elements.append(Spacer(1, 0.2 * inch))


def _html_to_paragraphs(html: str) -> list[str]:
    text = unescape(html or "")
    text = re.sub(r"<br\s*/?>", "\n", text, flags=re.I)
    text = re.sub(r"</p>", "\n\n", text, flags=re.I)
    text = re.sub(r"<[^>]+>", "", text)
    parts = [p.strip() for p in text.split("\n\n") if p.strip()]
    return parts or [text.strip() or "(empty waiver)"]
