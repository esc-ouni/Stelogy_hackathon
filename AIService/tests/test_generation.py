import json
import os
import unittest
from io import BytesIO
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from docx import Document
from fastapi import UploadFile

from app.main import generate_form, generate_form_stream


def create_docx() -> bytes:
    document = Document()
    document.add_paragraph("Nom")
    buffer = BytesIO()
    document.save(buffer)
    return buffer.getvalue()


def upload_docx() -> UploadFile:
    return UploadFile(filename="source.docx", file=BytesIO(create_docx()))


class FormGenerationTests(unittest.IsolatedAsyncioTestCase):
    async def test_generate_form_reads_chat_completion_text(self) -> None:
        expected = {
            "title": "Demande",
            "description": "Renseignez les informations.",
            "fields": [],
        }
        client = AsyncMock()
        client.chat.completions.create.return_value = SimpleNamespace(
            choices=[
                SimpleNamespace(
                    message=SimpleNamespace(content=json.dumps(expected)),
                    finish_reason="stop",
                )
            ]
        )

        with (
            patch.dict(os.environ, {"AIHUBMIX_API_KEY": "test-key"}),
            patch("app.main.AsyncOpenAI", return_value=client),
        ):
            result = await generate_form(upload_docx(), model="test-model")

        self.assertEqual(result.model_dump(), expected)
        client.chat.completions.create.assert_awaited_once()
        self.assertEqual(
            client.chat.completions.create.await_args.kwargs["model"],
            "test-model",
        )
        self.assertNotIn("input", client.chat.completions.create.await_args.kwargs)

    async def test_stream_form_relays_chat_completion_deltas_and_result(self) -> None:
        expected = {
            "title": "Demande",
            "description": "Renseignez les informations.",
            "fields": [],
        }
        response_text = json.dumps(expected)

        async def chunks():
            yield SimpleNamespace(
                choices=[
                    SimpleNamespace(
                        delta=SimpleNamespace(content=response_text[:20]),
                        finish_reason=None,
                    )
                ]
            )
            yield SimpleNamespace(
                choices=[
                    SimpleNamespace(
                        delta=SimpleNamespace(content=response_text[20:]),
                        finish_reason="stop",
                    )
                ]
            )

        client = AsyncMock()
        client.chat.completions.create.return_value = chunks()

        with (
            patch.dict(os.environ, {"AIHUBMIX_API_KEY": "test-key"}),
            patch("app.main.AsyncOpenAI", return_value=client),
        ):
            response = await generate_form_stream(upload_docx(), model="test-model")
            frames = [
                frame async for frame in response.body_iterator
            ]

        output = "".join(frames)
        self.assertIn("event: output_delta", output)
        self.assertIn("event: result", output)
        self.assertIn('"title": "Demande"', output)
        self.assertIn('"finish_reason": "stop"', output)
        client.chat.completions.create.assert_awaited_once()
        self.assertTrue(client.chat.completions.create.await_args.kwargs["stream"])


if __name__ == "__main__":
    unittest.main()
