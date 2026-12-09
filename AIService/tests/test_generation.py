import asyncio
import json
import os
import unittest
from io import BytesIO
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from docx import Document
from fastapi import UploadFile

from app.main import extract_source, generate_form, parse_generated_form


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


def completion(payload, reason="stop"):
    return SimpleNamespace(
        choices=[
            SimpleNamespace(
                message=SimpleNamespace(content=json.dumps(payload)),
                finish_reason=reason,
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

    async def test_retries_truncated_generation_with_larger_budget(self):
        expected = generated_form("Demande de congé", "depart", "Date de départ", "date")
        client = AsyncMock()
        client.chat.completions.create.side_effect = [
            completion({"start_lines": [1]}),
            completion({}, reason="length"),
            completion(expected),
        ]

        with (
            patch.dict(os.environ, {"AIHUBMIX_API_KEY": "test-key"}),
            patch("app.main.AsyncOpenAI", return_value=client),
        ):
            result = await generate_form(upload_docx(), model="test-model", job_id="job")

        self.assertEqual(result.title, expected["title"])
        _, first, retry = client.chat.completions.create.await_args_list
        self.assertGreater(retry.kwargs["max_tokens"], first.kwargs["max_tokens"])

    async def test_split_forms_keep_document_order(self):
        forms = [generated_form("Congés", "date", "Date", "date"),
                 generated_form("Frais", "montant", "Montant", "amount")]
        client = AsyncMock()
        second_started = asyncio.Event()

        async def complete(*, model, messages, max_tokens):
            if "Identify every distinct fillable form" in messages[0]["content"]:
                return completion({"start_lines": [1, 5]})
            if "Montant" in messages[1]["content"]:
                second_started.set()
                return completion(forms[1])
            await second_started.wait()
            return completion(forms[0])

        client.chat.completions.create.side_effect = complete
        with patch.dict(os.environ, {"AIHUBMIX_API_KEY": "test-key"}), patch("app.main.AsyncOpenAI", return_value=client):
            result = await asyncio.wait_for(generate_form(upload_docx(two_forms=True), model="test-model"), timeout=2)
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

    async def test_unusable_training_section_is_kept_as_separate_draft(self):
        document = Document()
        document.add_heading("RH9 Demande de formation", level=1)
        document.add_paragraph("Intitulé de la formation")
        document.add_heading("RH10 Évaluation de la formation", level=1)
        document.add_paragraph("Évaluation")
        buffer = BytesIO()
        document.save(buffer)
        data = buffer.getvalue()
        client = AsyncMock()
        first = generated_form("RH9 Demande de formation", "intitule", "Intitulé", "text")
        client.chat.completions.create.side_effect = [
            completion({"start_lines": [1, 3]}), completion(first), completion({"unusable": True}),
        ]
        with patch.dict(os.environ, {"AIHUBMIX_API_KEY": "test-key"}), patch("app.main.AsyncOpenAI", return_value=client):
            forms = (await generate_form(UploadFile(filename="training.docx", file=BytesIO(data)), model="test-model")).forms
            preview = await extract_source(UploadFile(filename="training.docx", file=BytesIO(data)))
        self.assertEqual([form.title for form in forms], ["RH9 Demande de formation", "RH10 Évaluation de la formation"])
        self.assertTrue(forms[0].fields)
        self.assertEqual(forms[1].fields, [])
        self.assertTrue(forms[1].analysis_warning)
        self.assertIn("RH10 Évaluation", preview["text"])
        self.assertEqual(client.chat.completions.create.await_count, 3)

    def test_rule_evidence_requires_a_grounded_quote_for_explicit_claims(self):
        proposal = generated_form("RH", "contrat", "Contrat", "select")
        proposal["fields"][0].update({
            "options": ["CDI", "CDD"], "requirement": "required",
            "requirement_evidence": {"evidence": "explicit", "source": "Durée du contrat obligatoire"},
            "choice_evidence": {"evidence": "explicit", "source": "Cocher un seul contrat"},
        })
        field = parse_generated_form(json.dumps(proposal), "Cocher un seul contrat\nCDI ou CDD").fields[0]
        self.assertEqual(field.requirement_evidence.evidence, "uncertain")
        self.assertEqual(field.requirement_evidence.source, "")
        self.assertEqual(field.choice_evidence.evidence, "explicit")

    def test_repairs_wrapped_responses_with_duplicate_names_and_null_metadata(self):
        proposal = generated_form("Demande", "name", "Nom", "text")
        proposal["fields"].append({"name": "name", "label": "Date de départ", "type": "date", "section": None})
        result = parse_generated_form("Proposition\n```json\n" + json.dumps({"forms": [proposal]}) + "\n```", "Nom\nDate de départ")
        self.assertEqual([(field.name, field.type) for field in result.fields], [("name", "text"), ("date_de_depart", "date")])
        self.assertTrue(result.analysis_warning)

    async def test_timeout_returns_editable_word_fields(self):
        client = AsyncMock()

        async def complete(*, model, messages, max_tokens):
            if "Identify every distinct fillable form" in messages[0]["content"]:
                return completion({"start_lines": [1]})
            await asyncio.sleep(10)

        client.chat.completions.create.side_effect = complete
        with (
            patch.dict(os.environ, {"AIHUBMIX_API_KEY": "test-key"}),
            patch("app.main.AsyncOpenAI", return_value=client),
            patch("app.main.ANALYSIS_TIMEOUT", 0.02),
        ):
            result = await asyncio.wait_for(generate_form(upload_docx(), model="test-model"), timeout=1)
        self.assertIn("time limit", result.analysis_warning)
        self.assertEqual(result.fields[0].label, "Date de départ")
