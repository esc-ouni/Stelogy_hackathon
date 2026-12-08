import json
import os
import unittest
from io import BytesIO
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from docx import Document
from fastapi import UploadFile

from app.main import generate_form, generate_form_stream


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


async def chunks(payload):
    response_text = json.dumps(payload)
    for text, reason in [(response_text[:20], None), (response_text[20:], "stop")]:
        yield SimpleNamespace(
            choices=[SimpleNamespace(delta=SimpleNamespace(content=text), finish_reason=reason)]
        )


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

        self.assertEqual(result.model_dump(), expected)
        self.assertEqual(client.chat.completions.create.await_count, 2)
        self.assertEqual(
            client.chat.completions.create.await_args.kwargs["model"],
            "test-model",
        )
        self.assertNotIn("input", client.chat.completions.create.await_args.kwargs)

    async def test_stream_returns_two_validated_forms_in_document_order(self) -> None:
        first = generated_form("Demande de congé", "depart", "Date de départ", "date")
        second = generated_form("Remboursement de frais", "montant", "Montant", "number")
        client = AsyncMock()
        client.chat.completions.create.side_effect = [
            completion({"start_lines": [1, 5]}),
            chunks(first),
            chunks(second),
        ]

        with (
            patch.dict(os.environ, {"AIHUBMIX_API_KEY": "test-key"}),
            patch("app.main.AsyncOpenAI", return_value=client),
        ):
            response = await generate_form_stream(upload_docx(two_forms=True), model="test-model")
            frames = [frame async for frame in response.body_iterator]

        output = "".join(frames)
        self.assertNotIn("event: output_delta", output)
        self.assertIn("Generating form 2 of 2.", output)
        self.assertIn('"finish_reason": "stop"', output)
        self.assertTrue(frames[-1].startswith("event: result\n"))
        self.assertEqual(json.loads(frames[-1].split("data: ", 1)[1]), {"forms": [first, second]})
        _, first_call, second_call = client.chat.completions.create.await_args_list
        first_source = first_call.kwargs["messages"][1]["content"]
        second_source = second_call.kwargs["messages"][1]["content"]
        self.assertIn("Date de départ", first_source)
        self.assertNotIn("Montant", first_source)
        self.assertIn("Montant", second_source)
        self.assertNotIn("Date de départ", second_source)
        self.assertTrue(first_call.kwargs["stream"])
        self.assertTrue(second_call.kwargs["stream"])

    async def test_stream_rejects_batch_when_second_draft_is_invalid(self) -> None:
        first = generated_form("Demande de congé", "depart", "Date de départ", "date")
        invalid = generated_form("Remboursement de frais", "montant", "Montant", "number")
        invalid["fields"] *= 2
        client = AsyncMock()
        client.chat.completions.create.side_effect = [
            completion({"start_lines": [1, 5]}),
            chunks(first),
            chunks(invalid),
        ]

        with (
            patch.dict(os.environ, {"AIHUBMIX_API_KEY": "test-key"}),
            patch("app.main.AsyncOpenAI", return_value=client),
        ):
            response = await generate_form_stream(upload_docx(two_forms=True), model="test-model")
            frames = [frame async for frame in response.body_iterator]

        self.assertNotIn("event: result", "".join(frames))
        self.assertTrue(frames[-1].startswith("event: error\n"))


if __name__ == "__main__":
    unittest.main()
