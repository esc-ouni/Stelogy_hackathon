import json
import os
import unittest
from io import BytesIO
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from docx import Document
from fastapi import UploadFile

from app.main import generate_form, parse_generated_form


def create_docx(*, two_forms: bool = False) -> bytes:
    document = Document()
    document.add_heading("Demande de congé", level=1)
    document.add_table(rows=1, cols=2).rows[0].cells[0].text = "Date de départ"
    if two_forms:
        document.add_page_break()
        document.add_heading("Remboursement de frais", level=1)
        document.add_table(rows=1, cols=2).rows[0].cells[0].text = "Montant"
    buffer = BytesIO()
    document.save(buffer)
    return buffer.getvalue()


def upload_docx(*, two_forms: bool = False) -> UploadFile:
    return UploadFile(filename="source.docx", file=BytesIO(create_docx(two_forms=two_forms)))


def completion(payload):
    return SimpleNamespace(
        choices=[
            SimpleNamespace(
                message=SimpleNamespace(content=json.dumps(payload)),
                finish_reason="stop",
            )
        ]
    )


def generated_form(title, name, label, field_type):
    return {
        "title": title,
        "description": "Renseignez les informations.",
        "fields": [{
            "name": name,
            "label": label,
            "type": field_type,
            "required": False,
            "options": [],
            "placeholder": None,
        }],
    }


class FormGenerationTests(unittest.IsolatedAsyncioTestCase):
    async def test_generate_form_reads_chat_completion_text(self) -> None:
        expected = generated_form("Demande de congé", "depart", "Date de départ", "date")
        client = AsyncMock()
        client.chat.completions.create.side_effect = [completion({"start_lines": [1]}), completion(expected)]

        with (
            patch.dict(os.environ, {"AIHUBMIX_API_KEY": "test-key"}),
            patch("app.main.AsyncOpenAI", return_value=client),
        ):
            result = await generate_form(upload_docx(), model="test-model")

        self.assertEqual(result.title, expected["title"])
        self.assertEqual(result.fields[0].label, "Date de départ")
        self.assertEqual(client.chat.completions.create.await_count, 2)
        self.assertEqual(
            client.chat.completions.create.await_args.kwargs["model"],
            "test-model",
        )
        self.assertNotIn("input", client.chat.completions.create.await_args.kwargs)

    async def test_split_forms_keep_document_order(self):
        forms = [generated_form("Congés", "date", "Date", "date"),
                 generated_form("Frais", "montant", "Montant", "amount")]
        client = AsyncMock()
        client.chat.completions.create.side_effect = [completion({"start_lines": [1, 5]}), *map(completion, forms)]
        with patch.dict(os.environ, {"AIHUBMIX_API_KEY": "test-key"}), patch("app.main.AsyncOpenAI", return_value=client):
            result = await generate_form(upload_docx(two_forms=True), model="test-model")
        self.assertEqual([form.title for form in result.forms], ["Congés", "Frais"])
        self.assertNotIn("Montant", client.chat.completions.create.await_args_list[1].kwargs["messages"][1]["content"])

    def test_invented_signer_contact_is_removed(self):
        proposal = generated_form("RH", "nom", "Nom", "text")
        proposal["signers"] = [{"name": "Jane", "role": "DRH", "email": "jane@example.com", "source": "Signature DRH"}]
        proposal["validator"] = {"role": "RH", "email": "rh@example.com", "source": "Validation RH rh@example.com"}
        parsed = parse_generated_form(json.dumps(proposal), "Signature DRH\nValidation RH rh@example.com")
        self.assertEqual(parsed.validator.email, "rh@example.com")
        self.assertEqual(parsed.signers[0].email, "")
        self.assertEqual(parsed.fields[0].requirement, "undetermined")
