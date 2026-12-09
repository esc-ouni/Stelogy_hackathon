import json
import os
import unittest
from io import BytesIO
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from docx import Document
from fastapi import UploadFile

from app.main import GenerationOutputError, generate_form, generate_form_stream, parse_generated_form


def create_docx(*, two_forms: bool = False) -> bytes:
    document = Document()
    document.add_heading("Demande de congé", level=1)
    document.add_table(rows=1, cols=2).rows[0].cells[0].text = "Date de départ"
    if two_forms:
        document.add_page_break()
        document.add_heading("Expense reimbursement", level=1)
        document.add_table(rows=1, cols=2).rows[0].cells[0].text = "Amount"
    buffer = BytesIO()
    document.save(buffer)
    return buffer.getvalue()


def upload_docx(*, two_forms: bool = False) -> UploadFile:
    return UploadFile(filename="source.docx", file=BytesIO(create_docx(two_forms=two_forms)))


def completion(payload, *, finish_reason="stop"):
    return SimpleNamespace(
        choices=[
            SimpleNamespace(
                message=SimpleNamespace(content=json.dumps(payload) if payload is not None else None),
                finish_reason=finish_reason,
            )
        ]
    )


def generated_form(title, name, label, field_type, *, description="Renseignez les informations."):
    return {
        "title": title,
        "description": description,
        "fields": [{
            "name": name,
            "label": label,
            "type": field_type,
            "required": False,
            "required_status": "undetermined",
            "requirement_basis": "uncertain",
            "requirement_source": None,
            "options": [],
            "placeholder": None,
            "visible_when": None,
        }],
    }


async def chunks(payload):
    response_text = json.dumps(payload)
    for text, reason in [(response_text[:20], None), (response_text[20:], "stop")]:
        yield SimpleNamespace(
            choices=[SimpleNamespace(delta=SimpleNamespace(content=text), finish_reason=reason)]
        )


async def length_limited_chunks(partial_text=None):
    yield SimpleNamespace(
        id="chatcmpl-test",
        choices=[SimpleNamespace(
            delta=SimpleNamespace(content=partial_text, reasoning_content="Private provider reasoning"),
            finish_reason="length",
        )],
    )
    yield SimpleNamespace(
        choices=[],
        usage=SimpleNamespace(
            prompt_tokens=200,
            completion_tokens=8192,
            completion_tokens_details=SimpleNamespace(reasoning_tokens=8192),
        ),
    )


class FormGenerationTests(unittest.IsolatedAsyncioTestCase):
    def test_visibility_rules_link_to_exact_options_of_earlier_fields(self) -> None:
        form = generated_form("Demande", "jours", "Jours de télétravail", "number")
        dependent = form["fields"][0]
        dependent["visible_when"] = {"field": "demande", "values": ["Télétravail"]}
        controller = generated_form("Demande", "demande", "Nature de la demande", "checkbox")["fields"][0]
        controller["options"] = ["Fonctions", "Télétravail"]
        form["fields"] = [controller, dependent]
        self.assertEqual(parse_generated_form(json.dumps(form)).model_dump(), form)

        form["fields"].reverse()
        with self.assertRaises(GenerationOutputError):
            parse_generated_form(json.dumps(form))

    async def test_generate_form_reads_chat_completion_text(self) -> None:
        expected = generated_form("Demande de congé", "depart", "Date de départ", "date")
        expected["fields"][0].update(
            required=True,
            required_status="required",
            requirement_basis="explicit",
            requirement_source="Date de départ obligatoire",
        )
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
        system_message = client.chat.completions.create.await_args.kwargs["messages"][0]
        self.assertIn("Use the language of the source form", system_message["content"])

    async def test_complete_retries_length_limits_in_detection_and_generation(self) -> None:
        expected = generated_form("Demande de congé", "depart", "Date de départ", "date")
        client = AsyncMock()
        client.chat.completions.create.side_effect = [
            completion(None, finish_reason="length"), completion({"start_lines": [1]}),
            completion(None, finish_reason="length"), completion(expected),
        ]
        with (
            patch.dict(os.environ, {"AIHUBMIX_API_KEY": "test-key"}),
            patch("app.main.AsyncOpenAI", return_value=client),
        ):
            result = await generate_form(upload_docx(), model="deepseek-v4-pro-0813")

        self.assertEqual(result.model_dump(), expected)
        calls = client.chat.completions.create.await_args_list
        self.assertEqual([call.kwargs["max_tokens"] for call in calls], [4096, 8192, 8192, 16384])
        self.assertTrue(all(call.kwargs["extra_body"] == {"thinking": {"type": "disabled"}} for call in calls))

    async def test_stream_recovers_from_reasoning_only_length_limit_and_logs_metadata(self) -> None:
        expected = generated_form("Demande de congé", "depart", "Date de départ", "date")
        client = AsyncMock()
        client.chat.completions.create.side_effect = [
            completion({"start_lines": [1]}), length_limited_chunks(), chunks(expected),
        ]
        with (
            patch.dict(os.environ, {"AIHUBMIX_API_KEY": "test-key"}),
            patch("app.main.AsyncOpenAI", return_value=client),
            self.assertLogs("ai_service.generation", level="INFO") as logged,
        ):
            response = await generate_form_stream(upload_docx(), model="deepseek-v4-pro-0813", job_id="job-123")
            frames = [frame async for frame in response.body_iterator]

        stream_output = "".join(frames)
        self.assertIn("Retrying with a larger budget", stream_output)
        self.assertNotIn("Private provider reasoning", stream_output)
        self.assertEqual(json.loads(frames[-1].split("data: ", 1)[1]), {"forms": [expected]})
        attempts = [call.kwargs for call in client.chat.completions.create.await_args_list]
        self.assertEqual([attempt["max_tokens"] for attempt in attempts], [4096, 8192, 16384])
        self.assertEqual(attempts[1]["stream_options"], {"include_usage": True})
        entries = [json.loads(record.getMessage()) for record in logged.records]
        self.assertTrue(all(record["job_id"] == "job-123" for record in entries))
        self.assertIn("provider_retry", [record["event"] for record in entries])
        self.assertEqual(entries[-1]["event"], "generation_completed")
        first_attempt = next(record for record in entries if record.get("finish_reason") == "length")
        self.assertEqual(first_attempt["reasoning_chunks"], 1)
        self.assertEqual(first_attempt["reasoning_tokens"], 8192)
        self.assertEqual(first_attempt["text_characters"], 0)
        self.assertNotIn("Private provider reasoning", " ".join(logged.output))
        self.assertNotIn("Date de départ", " ".join(logged.output))
        self.assertNotIn("test-key", " ".join(logged.output))

    async def test_stream_does_not_save_truncated_output_after_retry_is_exhausted(self) -> None:
        client = AsyncMock()
        client.chat.completions.create.side_effect = [
            completion({"start_lines": [1]}), length_limited_chunks(), length_limited_chunks('{"title":'),
        ]
        with (
            patch.dict(os.environ, {"AIHUBMIX_API_KEY": "test-key"}),
            patch("app.main.AsyncOpenAI", return_value=client),
        ):
            response = await generate_form_stream(upload_docx())
            frames = [frame async for frame in response.body_iterator]

        self.assertEqual(client.chat.completions.create.await_count, 3)
        self.assertNotIn("event: result", "".join(frames))
        self.assertIn("reached its output limit while generating form 1 after retrying", frames[-1])

    async def test_stream_returns_forms_in_their_source_languages_and_document_order(self) -> None:
        first = generated_form("Demande de congé", "depart", "Date de départ", "date")
        second = generated_form(
            "Expense reimbursement", "amount", "Amount", "number",
            description="Enter your expense details.",
        )
        legacy = {"title": first["title"], "description": first["description"], "fields": [{
            key: value for key, value in first["fields"][0].items()
            if key not in {"required_status", "requirement_basis", "requirement_source"}
        }]}
        client = AsyncMock()
        client.chat.completions.create.side_effect = [
            completion({"start_lines": [1, 5]}),
            chunks(legacy),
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
        steps = [
            json.loads(frame.split("data: ", 1)[1])["message"]
            for frame in frames
            if frame.startswith("event: progress\n")
        ]
        self.assertEqual(steps, [
            "DOCX text extracted.",
            "Identifying forms in the document.",
            "Generating form 1 of 2.",
            "Receiving draft 1 of 2.",
            "Validating form 1 of 2.",
            "Generating form 2 of 2.",
            "Receiving draft 2 of 2.",
            "Validating form 2 of 2.",
        ])
        self.assertIn('"finish_reason": "stop"', output)
        self.assertTrue(frames[-1].startswith("event: result\n"))
        self.assertEqual(json.loads(frames[-1].split("data: ", 1)[1]), {"forms": [first, second]})
        _, first_call, second_call = client.chat.completions.create.await_args_list
        first_source = first_call.kwargs["messages"][1]["content"]
        second_source = second_call.kwargs["messages"][1]["content"]
        self.assertIn("Date de départ", first_source)
        self.assertNotIn("Amount", first_source)
        self.assertIn("Amount", second_source)
        self.assertNotIn("Date de départ", second_source)
        for call in (first_call, second_call):
            self.assertIn("main language of the supplied form excerpt", call.kwargs["messages"][0]["content"])
        self.assertTrue(first_call.kwargs["stream"])
        self.assertTrue(second_call.kwargs["stream"])

    async def test_stream_rejects_batch_when_second_draft_is_invalid(self) -> None:
        first = generated_form("Demande de congé", "depart", "Date de départ", "date")
        invalid = generated_form(
            "Expense reimbursement", "amount", "Amount", "number",
            description="Enter your expense details.",
        )
        invalid["fields"] *= 2
        client = AsyncMock()
        client.chat.completions.create.side_effect = [
            completion({"start_lines": [1, 5]}),
            chunks(first),
            chunks(invalid),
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
        self.assertIn("Retrying generation", "".join(frames))

    async def test_stream_recovers_from_an_invalid_visibility_rule(self) -> None:
        valid = generated_form("Demande", "jours", "Jours de télétravail", "number")
        invalid = generated_form("Demande", "jours", "Jours de télétravail", "number")
        invalid["fields"][0]["visible_when"] = {"field": "demande", "values": ["Télétravail"]}
        client = AsyncMock()
        client.chat.completions.create.side_effect = [completion({"start_lines": [1]}), chunks(invalid), chunks(valid)]

        with (
            patch.dict(os.environ, {"AIHUBMIX_API_KEY": "test-key"}),
            patch("app.main.AsyncOpenAI", return_value=client),
        ):
            response = await generate_form_stream(upload_docx())
            frames = [frame async for frame in response.body_iterator]

        self.assertIn("Retrying generation", "".join(frames))
        self.assertTrue(frames[-1].startswith("event: result\n"))
        retry_prompt = client.chat.completions.create.await_args.kwargs["messages"][0]["content"]
        self.assertIn("The previous draft failed validation", retry_prompt)


if __name__ == "__main__":
    unittest.main()
