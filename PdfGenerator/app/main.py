import json
import os
from io import BytesIO
from pathlib import Path
from threading import Lock
from xml.sax.saxutils import escape

from fastapi import FastAPI, Response
from pydantic import Base64Bytes, BaseModel, Field, JsonValue
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import Image, KeepTogether, Paragraph, SimpleDocTemplate, Spacer

LOGO_PATH = Path(__file__).with_name("assets") / "stelogy.png"
FONT_DIRECTORY = Path("/usr/share/fonts/truetype/dejavu")
pdfmetrics.registerFont(TTFont("FormText", os.getenv("PDF_FONT_REGULAR", str(FONT_DIRECTORY / "DejaVuSans.ttf"))))
pdfmetrics.registerFont(TTFont("FormLabel", os.getenv("PDF_FONT_BOLD", str(FONT_DIRECTORY / "DejaVuSans-Bold.ttf"))))
LABEL_STYLE = ParagraphStyle(
    "FieldLabel", fontName="FormLabel", fontSize=10, leading=14,
    textColor=colors.HexColor("#45434a"), spaceAfter=4, keepWithNext=True,
)
ANSWER_STYLE = ParagraphStyle(
    "FieldAnswer", fontName="FormText", fontSize=11, leading=16,
    textColor=colors.HexColor("#1e1d23"), spaceAfter=15,
)
render_lock = Lock()
app = FastAPI(title="PdfGenerator")


class PdfField(BaseModel):
    label: str
    value: JsonValue


class PdfDocument(BaseModel):
    title: str
    fields: list[PdfField]
    signature_png: Base64Bytes | None = Field(default=None, max_length=750_000, repr=False)


def answer_text(value: JsonValue) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "Yes" if value else "No"
    if isinstance(value, list):
        return "\n".join(text for item in value if (text := answer_text(item)).strip())
    if isinstance(value, dict):
        return json.dumps(value, ensure_ascii=False)
    return str(value)


def paragraph_text(text: str) -> str:
    return "<br/>".join(escape(line) for line in text.splitlines())


def fitted_image(source: str | BytesIO, width: int, height: int) -> Image:
    image = Image(source, hAlign="LEFT", mask="auto")
    scale = min(1, width / image.imageWidth, height / image.imageHeight)
    image.drawWidth = image.imageWidth * scale
    image.drawHeight = image.imageHeight * scale
    return image


def render_pdf(document: PdfDocument) -> bytes:
    output = BytesIO()
    pdf = SimpleDocTemplate(
        output, pagesize=A4, title=document.title, author="Formcraft",
        leftMargin=48, rightMargin=48, topMargin=42, bottomMargin=42,
    )
    elements = [fitted_image(str(LOGO_PATH), 148, 54), Spacer(1, 24)]
    for field in document.fields:
        answer = answer_text(field.value)
        if not answer.strip():
            continue
        elements.append(Paragraph(paragraph_text(field.label), LABEL_STYLE))
        elements.append(Paragraph(paragraph_text(answer), ANSWER_STYLE))
    if document.signature_png:
        elements.append(KeepTogether([
            Paragraph("Signature", LABEL_STYLE),
            fitted_image(BytesIO(document.signature_png), 220, 84),
        ]))

    with render_lock:
        pdf.build(elements)
    return output.getvalue()


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.post("/api/pdf", response_class=Response, responses={200: {"content": {"application/pdf": {}}}})
def generate_pdf(document: PdfDocument) -> Response:
    return Response(render_pdf(document), media_type="application/pdf", headers={"Cache-Control": "no-store"})
