from datetime import datetime
from pathlib import Path

from reportlab.lib import colors, pagesizes
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import inch
from reportlab.platypus import (
    SimpleDocTemplate,
    Paragraph,
    Spacer,
    Table,
    TableStyle,
    Image,
)

from core.controllers.speed_session_controller import SpeedSessionController
from core.models.registration import EventRegistration
from core.models.round import Round


class ExportController:

    def __init__(self, *, event, class_key: str):
        self.event = event
        self.class_key = class_key

        self.export_dir = Path("exports")
        self.export_dir.mkdir(exist_ok=True)

    async def export_class_pdf(self) -> Path:
        speed_controller = SpeedSessionController(
            event=self.event,
            class_key=self.class_key,
        )

        if speed_controller.session_info():
            return self._export_speed_pdf()
        else:
            return self._export_bracket_pdf()

    # ==========================================================
    # COMMON HEADER
    # ==========================================================

    def _build_header(self, elements, styles):
        # Logo (if exists)
        if self.event.image_url:
            logo_path = Path(self.event.image_url.lstrip("/"))
            if logo_path.exists():
                img = Image(str(logo_path))
                img.drawHeight = 1.2 * inch
                img.drawWidth = 2.5 * inch
                elements.append(img)
                elements.append(Spacer(1, 0.2 * inch))

        # Event Title
        elements.append(
            Paragraph(
                self.event.name,
                ParagraphStyle(
                    name="EventTitle",
                    parent=styles["Title"],
                    fontSize=22,
                    textColor=colors.HexColor("#1a1a1a"),
                ),
            )
        )

        elements.append(
            Paragraph(
                f"Class: {self._get_class_name()}",
                ParagraphStyle(
                    name="SubTitle",
                    parent=styles["Heading2"],
                    fontSize=14,
                    textColor=colors.HexColor("#555555"),
                ),
            )
        )

        elements.append(Spacer(1, 0.3 * inch))

    def _get_class_name(self) -> str:
        event_class = next(
            (c for c in self.event.classes if c.key == self.class_key),
            None,
        )
        return event_class.name if event_class else self.class_key
    # ==========================================================
    # SPEED EXPORT (Professional)
    # ==========================================================

    def _export_speed_pdf(self) -> Path:
        file_path = self.export_dir / f"{self.event.name}_{self.class_key}_speed.pdf"

        doc = SimpleDocTemplate(
            str(file_path),
            pagesize=pagesizes.LETTER,
            rightMargin=36,
            leftMargin=36,
        )

        elements = []
        styles = getSampleStyleSheet()

        self._build_header(elements, styles)

        speed_controller = SpeedSessionController(
            event=self.event,
            class_key=self.class_key,
        )

        session = speed_controller.session_info()

        # --------------------------------------------------
        # Get all registrations for this class
        # --------------------------------------------------
        regs = list(
            EventRegistration.objects(
                event=self.event,
                class_key=self.class_key,
            )
        )

        # --------------------------------------------------
        # Determine if session has started
        # --------------------------------------------------
        session_started = session and session.started_at

        if session_started:
            regs = [r for r in regs if r.top_speed is not None]
            regs.sort(key=lambda r: r.top_speed or 0, reverse=True)
            header_label = "PWC #"
        else:
            # No sorting by speed if session not started
            regs.sort(key=lambda r: r.created_at or 0)
            header_label = "PWC #"

        # --------------------------------------------------
        # Build table data
        # --------------------------------------------------
        data = [[header_label, "Rider", "Top Speed (mph)"]]

        for r in regs:
            rider_name = r.racer.full_name if r.racer else "Unknown"
            pwc_label = (r.pwc_identifier or "").strip() or "—"

            mph_value = (
                f"{r.top_speed:.2f}"
                if session_started and r.top_speed is not None
                else "-"
            )

            data.append([
                pwc_label,
                rider_name,
                mph_value,
            ])

        table = Table(data, hAlign="LEFT", colWidths=[60, 300, 100])

        table.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#222222")),
            ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
            ("GRID", (0, 0), (-1, -1), 0.5, colors.grey),
            ("FONTNAME", (0, 0), (-1, -1), "Helvetica"),
            ("FONTSIZE", (0, 0), (-1, -1), 10),
            ("ALIGN", (0, 0), (0, -1), "CENTER"),
            ("ALIGN", (-1, 1), (-1, -1), "RIGHT"),
            ("ROWHEIGHT", (0, 0), (-1, -1), 18),
        ]))

        elements.append(table)
        elements.append(Spacer(1, 0.5 * inch))

        elements.append(
            Paragraph(
                f"Generated: {datetime.utcnow().strftime('%Y-%m-%d %H:%M UTC')}",
                styles["Normal"],
            )
        )

        doc.build(elements)
        return file_path

    # ==========================================================
    # BRACKET EXPORT (Landscape + Professional)
    # ==========================================================

    def _export_bracket_pdf(self) -> Path:
        file_path = self.export_dir / f"{self.event.name}_{self.class_key}_bracket.pdf"

        doc = SimpleDocTemplate(
            str(file_path),
            pagesize=pagesizes.landscape(pagesizes.LETTER),
            rightMargin=36,
            leftMargin=36,
        )

        elements = []
        styles = getSampleStyleSheet()

        self._build_header(elements, styles)

        rounds = Round.objects(
            event=self.event,
            class_key=self.class_key,
        ).order_by("round_number")

        for round_obj in rounds:
            elements.append(
                Paragraph(
                    f"Round {round_obj.round_number}",
                    styles["Heading3"],
                )
            )
            elements.append(Spacer(1, 0.2 * inch))

            data = [["Bracket", "Racer A", "Racer B", "Winner"]]

            bracket_headers = {"W": "Winners", "L": "Losers", "C": "Championship"}

            for m in round_obj.matchups:
                racer_a = (
                    m.racer_a.racer.full_name
                    if m.racer_a else "BYE"
                )
                racer_b = (
                    m.racer_b.racer.full_name
                    if m.racer_b else "BYE"
                )
                winner = (
                    m.winner.racer.full_name
                    if m.winner else "-"
                )

                data.append([
                    bracket_headers.get(m.bracket, m.bracket),
                    racer_a,
                    racer_b,
                    winner,
                ])

            table = Table(
                data,
                colWidths=[60, 220, 220, 220],
                repeatRows=1,
            )

            table.setStyle(TableStyle([
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#111111")),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                ("GRID", (0, 0), (-1, -1), 0.4, colors.grey),
                ("FONTNAME", (0, 0), (-1, -1), "Helvetica"),
                ("FONTSIZE", (0, 0), (-1, -1), 9),
                ("ROWHEIGHT", (0, 0), (-1, -1), 16),
            ]))

            elements.append(table)
            elements.append(Spacer(1, 0.4 * inch))

        elements.append(
            Paragraph(
                f"Generated: {datetime.utcnow().strftime('%Y-%m-%d %H:%M UTC')}",
                styles["Normal"],
            )
        )

        doc.build(elements)
        return file_path
