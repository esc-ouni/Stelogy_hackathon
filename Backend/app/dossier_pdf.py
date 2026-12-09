from datetime import UTC, datetime
from io import BytesIO
from pathlib import Path
from xml.sax.saxutils import escape

import reportlab
from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer

from app.localization import current_language, translate


FONT_DIRECTORY = Path(reportlab.__file__).parent / "fonts"
pdfmetrics.registerFont(TTFont("DossierSans", str(FONT_DIRECTORY / "Vera.ttf")))
pdfmetrics.registerFont(TTFont("DossierSans-Bold", str(FONT_DIRECTORY / "VeraBd.ttf")))

INK = colors.HexColor("#24233a")
ACCENT = colors.HexColor("#5541b1")
MUTED = colors.HexColor("#5c5970")
RULE = colors.HexColor("#dfdbe9")


def readable_answer(value):
    if isinstance(value, bool):
        return translate("Yes" if value else "No")
    if isinstance(value, list):
        return "\n".join(f"• {item}" for item in value)
    return "" if value is None else str(value)


def make_pdf(snapshot, steps, digest):
    output = BytesIO()
    styles = getSampleStyleSheet()
    for name in ("Title", "Heading2", "Heading3", "Heading4", "BodyText"):
        style = styles[name]
        style.fontName = "DossierSans" if name == "BodyText" else "DossierSans-Bold"
        style.textColor = INK
        style.alignment = TA_LEFT
        style.leading = max(style.leading, style.fontSize + 3)
    styles["Heading2"].textColor = ACCENT
    timestamp = "%d/%m/%Y %H:%M:%S UTC" if current_language.get() == "fr" else "%Y-%m-%d %H:%M:%S UTC"

    def format_timestamp(value):
        if value.tzinfo is None:
            value = value.replace(tzinfo=UTC)
        return value.astimezone(UTC).strftime(timestamp)

    def paragraph(value, style="BodyText"):
        text = escape(value.replace("\r\n", "\n").replace("\r", "\n")).replace("\n", "<br />")
        return Paragraph(text, styles[style])

    story = [
        paragraph(snapshot["title"], "Title"),
        paragraph(translate("Version {number}", number=snapshot["version"])),
    ]
    if snapshot["description"]:
        story.append(paragraph(snapshot["description"]))
    story.extend([Spacer(1, 10), paragraph(translate("Approved responses"), "Heading2")])

    fields = snapshot["fields"]
    responses = snapshot["responses"]
    section = None
    for field in fields:
        if field["name"] not in responses:
            continue
        next_section = field.get("section")
        if next_section and next_section != section:
            story.append(paragraph(next_section, "Heading3"))
        section = next_section
        story.append(paragraph(field["label"], "Heading4"))
        value = responses[field["name"]]
        if field["type"] == "table" and value:
            labels = field.get("rows") or []
            for index, row in enumerate(value):
                row_label = labels[index] if index < len(labels) else translate("Row {number}", number=index + 1)
                story.append(paragraph(row_label, "Heading4"))
                for column, cell in zip(field["columns"], row):
                    story.append(paragraph(f"{column}: {cell}"))
        else:
            story.append(paragraph(readable_answer(value) or "—"))

    story.append(paragraph(translate("Validation"), "Heading2"))
    reviewer_role = snapshot.get("validator_role") or ""
    reviewer = " — ".join(filter(None, (translate(reviewer_role), snapshot.get("validator_name"), snapshot.get("validated_by"))))
    if reviewer:
        story.append(paragraph(reviewer))
    if snapshot.get("validated_at"):
        story.append(paragraph(format_timestamp(datetime.fromisoformat(snapshot["validated_at"]))))

    if snapshot.get("attachments"):
        story.append(paragraph(translate("Attachments kept with the dossier"), "Heading2"))
        labels = {field["name"]: field["label"] for field in fields}
        for item in snapshot["attachments"]:
            label = labels.get(item.get("field_name"))
            story.append(paragraph(f"{label} — {item['filename']}" if label else item["filename"]))

    story.append(paragraph(translate("Signatures"), "Heading2"))
    for step in steps:
        story.append(paragraph(f"{translate(step.role)} — {step.name}", "Heading4"))
        story.append(paragraph(f"{step.email} — {translate('Signed on {date}', date=format_timestamp(step.decided_at))}"))
    story.extend([Spacer(1, 12), paragraph(translate("SHA-256 fingerprint of the approved dossier: {digest}", digest=digest))])

    def page_details(canvas, doc):
        width, height = doc.pagesize
        canvas.saveState()
        canvas.setFillColor(ACCENT)
        canvas.setFont("DossierSans-Bold", 10)
        canvas.drawString(doc.leftMargin, height - 33, "RH Flow")
        canvas.setStrokeColor(RULE)
        canvas.line(doc.leftMargin, height - 42, width - doc.rightMargin, height - 42)
        canvas.line(doc.leftMargin, 40, width - doc.rightMargin, 40)
        canvas.setFillColor(MUTED)
        canvas.setFont("DossierSans", 9)
        canvas.drawRightString(width - doc.rightMargin, 25, translate("Page {number}", number=doc.page))
        canvas.restoreState()

    document = SimpleDocTemplate(output, pagesize=A4, title=snapshot["title"], author="RH Flow",
                                 topMargin=50, bottomMargin=52, leftMargin=48, rightMargin=48)
    document.build(story, onFirstPage=page_details, onLaterPages=page_details)
    return output.getvalue()
