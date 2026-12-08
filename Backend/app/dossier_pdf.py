from datetime import UTC
from io import BytesIO
from xml.sax.saxutils import escape

from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer


def readable_answer(value):
    if isinstance(value, bool):
        return "Oui" if value else "Non"
    if isinstance(value, list):
        return ", ".join(value)
    return "" if value is None else str(value)


def make_pdf(snapshot, steps, digest):
    output = BytesIO()
    styles = getSampleStyleSheet()

    def paragraph(value, style="BodyText"):
        return Paragraph(escape(value).replace("\n", "<br />"), styles[style])

    story = [
        paragraph(snapshot["title"], "Title"),
        paragraph(f"Version {snapshot['version']}"),
        paragraph(snapshot["description"]),
        Spacer(1, 16),
        paragraph("Réponses validées", "Heading2"),
    ]
    for field in snapshot["fields"]:
        if field["type"] == "table":
            story.append(paragraph(field["label"], "Heading3"))
            for i, row in enumerate(snapshot["responses"].get(field["name"]) or []):
                labels = field.get("rows") or []
                story.append(paragraph(labels[i] if i < len(labels) else str(i + 1), "Heading4"))
                for column, cell in zip(field["columns"], row):
                    story.append(paragraph(f"{column} : {cell}"))
        elif field["name"] in snapshot["responses"]:
            story.extend([
                paragraph(field["label"], "Heading3"),
                paragraph(readable_answer(snapshot["responses"][field["name"]])),
            ])
    story.append(paragraph("Signatures", "Heading2"))
    for step in steps:
        signed_at = step.decided_at.replace(tzinfo=UTC).strftime("%Y-%m-%d %H:%M:%S UTC")
        story.append(paragraph(f"{step.role} — {step.name} ({step.email}) — {signed_at}"))
    story.append(paragraph(f"Empreinte SHA-256 du dossier validé : {digest}"))
    SimpleDocTemplate(output, title=snapshot["title"]).build(story)
    return output.getvalue()
