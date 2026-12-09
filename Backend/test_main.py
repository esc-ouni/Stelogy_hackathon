import asyncio
import unittest
from io import BytesIO
from types import SimpleNamespace
from zipfile import ZIP_DEFLATED, ZipFile

from fastapi import HTTPException
from sqlalchemy import inspect
from sqlalchemy.ext.asyncio import create_async_engine

from app.main import app, health_check, is_valid_docx, migrate_sqlite_schema
from app.validation import validate_submission


def create_minimal_docx() -> bytes:
    content_types = b"""\
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
  <Override PartName="/word/document.xml"
    ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>
</Types>
"""
    document = b"<w:document xmlns:w='http://schemas.openxmlformats.org/wordprocessingml/2006/main'/>"
    buffer = BytesIO()
    with ZipFile(buffer, "w", ZIP_DEFLATED) as package:
        package.writestr("[Content_Types].xml", content_types)
        package.writestr("word/document.xml", document)
    return buffer.getvalue()


class BackendTests(unittest.TestCase):
    def test_generation_socket_authenticates_and_registers_only_its_owner(self):
        from unittest.mock import AsyncMock, patch

        from fastapi.testclient import TestClient
        from app.generation_notifications import connections, notify_generation_complete

        owner = SimpleNamespace(id="owner", email="owner@example.com")
        origin = "http://localhost:8080"
        forms = [{"id": "leave", "title": "Leave request"}, {"id": "expenses", "title": "Expense report"}]

        async def send():
            async with asyncio.timeout(2):
                while owner.id not in connections:
                    await asyncio.sleep(0)
            await notify_generation_complete("another-owner", "private-job", forms)
            await notify_generation_complete(owner.id, "job", forms)

        with (
            patch("app.generation_notifications.SessionLocal", return_value=AsyncMock()),
            patch("app.generation_notifications.get_clerk_hr_user", new=AsyncMock(return_value=owner)) as auth,
            patch.dict("os.environ", {"TEMPLATE_ADMIN_EMAILS": owner.email}),
            patch("app.generation_notifications.CLERK_AUTHORIZED_PARTIES", {origin}),
        ):
            client = TestClient(app)
            with client.websocket_connect("/api/ws/form-generation", headers={"Origin": origin}) as socket:
                socket.send_text("test-token")
                socket.portal.call(send)
                self.assertEqual(socket.receive_json(), {
                    "type": "generation_completed", "job_id": "job", "forms": forms,
                })
            self.assertEqual(auth.await_args.args[0], "test-token")
            self.assertNotIn(owner.id, connections)

    def test_api_health_route_is_available(self):
        self.assertIn("/api/health", set(app.openapi()["paths"]))
        self.assertEqual(asyncio.run(health_check()), {"status": "ok"})

    def test_docx_validation_rejects_non_docx_and_accepts_docx_package(self):
        self.assertFalse(is_valid_docx(b"not a Word document"))
        self.assertTrue(is_valid_docx(create_minimal_docx()))

    def test_submission_requires_fields_and_rejects_unknown_fields(self):
        form = SimpleNamespace(
            form_fields=[
                {"name": "full_name", "label": "Full name", "required": True, "type": "text"},
            ],
        )

        validate_submission(form, {"full_name": "Ada"})
        with self.assertRaises(HTTPException) as missing_field:
            validate_submission(form, {})
        self.assertEqual(missing_field.exception.status_code, 422)

        with self.assertRaises(HTTPException) as unknown_field:
            validate_submission(form, {"full_name": "Ada", "unexpected": "value"})
        self.assertEqual(unknown_field.exception.status_code, 422)

    def test_conditional_requirement_for_multiple_choice(self):
        form = SimpleNamespace(form_fields=[
            {"name": "requests", "label": "Requests", "type": "checkbox", "options": ["Hire", "Replace"]},
            {"name": "person", "label": "Replacement", "type": "text", "required": True,
             "visible_when": {"field": "requests", "equals": "Replace"}},
        ])
        validate_submission(form, {"requests": ["Hire"]})
        with self.assertRaises(HTTPException):
            validate_submission(form, {"requests": ["Hire", "Replace"]})
        validate_submission(form, {"requests": ["Hire", "Replace"], "person": "Employee"})

    def test_sqlite_migration_preserves_existing_tables(self):
        async def migrate_legacy_schema():
            engine = create_async_engine("sqlite+aiosqlite:///:memory:")
            try:
                async with engine.begin() as connection:
                    await connection.exec_driver_sql("CREATE TABLE forms (id TEXT PRIMARY KEY)")
                    await connection.exec_driver_sql("CREATE TABLE hr_users (id TEXT PRIMARY KEY)")
                    await connection.exec_driver_sql(
                        "CREATE TABLE form_generation_jobs (id TEXT PRIMARY KEY)"
                    )
                    await connection.exec_driver_sql(
                        "CREATE TABLE form_submissions (id TEXT PRIMARY KEY)"
                    )
                    await connection.exec_driver_sql("CREATE TABLE template_workflows (form_id TEXT PRIMARY KEY)")
                    await connection.exec_driver_sql("CREATE TABLE signature_steps (dossier_id TEXT, decision TEXT)")
                    await connection.exec_driver_sql("INSERT INTO signature_steps VALUES ('previous', 'sign')")
                    await connection.exec_driver_sql("CREATE TABLE dossiers (id TEXT PRIMARY KEY)")
                    await connection.exec_driver_sql("INSERT INTO dossiers VALUES ('previous')")
                    await connection.run_sync(migrate_sqlite_schema)
                    reviewed = (await connection.exec_driver_sql(
                        "SELECT validator_name, validator_role FROM template_workflows"
                    )).keys()
                    self.assertEqual(list(reviewed), ["validator_name", "validator_role"])
                    previous = (await connection.exec_driver_sql(
                        "SELECT decision, decision_digest FROM signature_steps WHERE dossier_id = 'previous'"
                    )).one()
                    self.assertEqual(tuple(previous), ("sign", None))
                    language = await connection.exec_driver_sql("SELECT language FROM dossiers WHERE id = 'previous'")
                    self.assertEqual(language.scalar_one(), "en")
                    form_columns = await connection.run_sync(
                        lambda sync_connection: {
                            column["name"]
                            for column in inspect(sync_connection).get_columns("forms")
                        }
                    )
                    user_columns = await connection.run_sync(
                        lambda sync_connection: {
                            column["name"]
                            for column in inspect(sync_connection).get_columns("hr_users")
                        }
                    )
                    job_columns = await connection.run_sync(
                        lambda sync_connection: {
                            column["name"]
                            for column in inspect(sync_connection).get_columns(
                                "form_generation_jobs"
                            )
                        }
                    )
                    submission_columns = await connection.run_sync(
                        lambda sync_connection: {
                            column["name"]
                            for column in inspect(sync_connection).get_columns(
                                "form_submissions"
                            )
                        }
                    )
                return form_columns, user_columns, job_columns, submission_columns
            finally:
                await engine.dispose()

        form_columns, user_columns, job_columns, submission_columns = asyncio.run(
            migrate_legacy_schema()
        )
        self.assertIn("source_job_id", form_columns)
        self.assertIn("clerk_user_id", user_columns)
        self.assertIn("document_data", job_columns)
        self.assertIn("model_id", job_columns)
        self.assertIn("form_ids", job_columns)
        self.assertEqual(submission_columns, {"id"})


class JobTests(unittest.IsolatedAsyncioTestCase):
    async def test_uploaded_job_wakes_idle_worker(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from unittest.mock import AsyncMock, patch

        import httpx
        from sqlalchemy.ext.asyncio import async_sessionmaker

        from app.database import get_db
        from app.models import FormGenerationJob, HRUser
        from app.security import get_current_user

        started = asyncio.Event()

        async def analyze(job_id, filename, document, model):
            self.assertEqual(document, source)
            started.set()

        async def get_test_db():
            async with sessions() as db:
                yield db

        user = HRUser(id="owner", email="owner@example.com")
        source = create_minimal_docx()
        with TemporaryDirectory() as directory:
            path = Path(directory) / "queue.sqlite"
            engine = create_async_engine(f"sqlite+aiosqlite:///{path}")
            sessions = async_sessionmaker(engine, expire_on_commit=False)
            with (
                patch("app.main.engine", engine),
                patch("app.main.SessionLocal", sessions),
                patch("app.main.process_generation_job", analyze),
                patch.dict(app.dependency_overrides, {get_db: get_test_db, get_current_user: lambda: user}),
                patch.dict("os.environ", {"TEMPLATE_ADMIN_EMAILS": user.email}),
            ):
                async with app.router.lifespan_context(app):
                    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
                        accepted = await client.post("/api/forms/generate", files={"file": ("request.docx", source)})
                        self.assertEqual(accepted.status_code, 202, accepted.text)
                        await asyncio.wait_for(started.wait(), timeout=2)
                        job_path = f"/api/form-generation-jobs/{accepted.json()['id']}"
                        job = (await client.get(job_path)).json()
                        self.assertEqual(job["status"], "processing")
                        self.assertEqual((await client.get("/api/form-generation-jobs")).json(), [job])
                        with patch("app.workflows.document_request", new=AsyncMock(
                            return_value=httpx.Response(200, json={"text": "Source preview text"})
                        )) as extract:
                            manual = await client.post("/api/forms/generate", data={"analyze": "false"},
                                                       files={"file": ("request.docx", source)})
                            self.assertEqual(manual.status_code, 202, manual.text)
                            result = manual.json()
                            self.assertEqual(result["status"], "completed")
                            jobs = "/api/form-generation-jobs"
                            latest = await client.get(jobs, params={"limit": 1})
                            self.assertEqual([item["id"] for item in latest.json()], [result["id"]])
                            older = await client.get(jobs, params={"limit": 1, "before": result["id"]})
                            self.assertEqual(older.json(), [job])
                            statuses = await client.get(jobs, params=[("job_id", job["id"]), ("job_id", "missing")])
                            self.assertEqual(statuses.json(), [job])
                            extract.assert_not_awaited()
                            template = f"/api/templates/{result['form_ids'][0]}"
                            self.assertEqual((await client.get(template)).json()["fields"], [])
                            drafts = await client.get("/api/templates", params={"drafts": "true", "limit": 1})
                            self.assertEqual([draft["id"] for draft in drafts.json()], result["form_ids"])
                            opened = await client.get(f"{template}/source-text")
                            self.assertEqual(opened.json(), {"text": "Source preview text"})
                            self.assertEqual(opened.headers["cache-control"], "no-store")
                            extract.assert_awaited_once_with("/api/documents/extract", "request.docx", source, timeout=20)
                            with patch.dict("os.environ", {"TEMPLATE_ADMIN_EMAILS": ""}):
                                unauthorized = await client.get(f"{template}/source-text")
                                self.assertEqual(unauthorized.status_code, 404)
                                self.assertEqual(extract.await_count, 1)

                        with patch("app.main.generation_models", new=AsyncMock(return_value=httpx.Response(
                            200, request=httpx.Request("GET", "http://ai-service:8001/api/models"),
                            json={"default_model": "default-model", "models": ["alternate-model"]},
                        ))):
                            models = await client.get("/api/form-generation-models")
                            self.assertEqual(models.json()["models"], ["alternate-model"])
                            with patch.dict("os.environ", {"TEMPLATE_ADMIN_EMAILS": ""}):
                                self.assertEqual((await client.get("/api/form-generation-models")).status_code, 403)
                        async with sessions() as db:
                            original = await db.get(FormGenerationJob, accepted.json()["id"])
                            original.status = "failed"
                            original.error = "Analysis timed out"
                            await db.commit()
                        retry = await client.post(f"{job_path}/retry", data={"model": "alternate-model"})
                        self.assertEqual(retry.status_code, 202, retry.text)
                        self.assertEqual(retry.json()["model_id"], "alternate-model")
                        self.assertNotEqual(retry.json()["id"], original.id)
                        self.assertEqual((await client.get(job_path)).json()["status"], "failed")

    async def test_import_retains_source_on_success_and_failure(self):
        from unittest.mock import AsyncMock, patch
        import httpx
        from sqlalchemy.ext.asyncio import async_sessionmaker
        from app.database import Base
        from app.main import process_generation_job
        from app.models import Form, FormGenerationJob, HRUser, TemplateWorkflow

        engine = create_async_engine("sqlite+aiosqlite:///:memory:")
        self.addAsyncCleanup(engine.dispose)
        sessions = async_sessionmaker(engine, expire_on_commit=False)
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        source = create_minimal_docx()
        result = {"title": "Staff request", "fields": [], "signers": [{"name": "Director", "role": "Director"}],
                  "validator": {"role": "Reviewer", "email": "reviewer@example.com", "source": "Reviewer: reviewer@example.com"}}
        async with sessions() as db:
            db.add(HRUser(id="owner", email="owner@example.com"))
            for key in ("successful", "failed"):
                db.add(FormGenerationJob(id=key, owner_id="owner", source_filename="request.docx",
                                         document_data=source, status="processing"))
            await db.commit()
        second = {**result, "title": "Expense report"}

        async def check_notification(owner_id, job_id, forms):
            async with sessions() as db:
                saved_job = await db.get(FormGenerationJob, job_id)
                self.assertEqual(saved_job.status, "completed")
                self.assertEqual(saved_job.owner_id, owner_id)
                self.assertEqual(saved_job.form_ids, [form["id"] for form in forms])
                self.assertEqual([form["title"] for form in forms], [result["title"], second["title"]])

        for key, response in [("successful", httpx.Response(200, json={"forms": [result, second]})),
                              ("failed", httpx.Response(503, json={"detail": "Provider unavailable"}))]:
            with (
                patch("app.main.SessionLocal", sessions),
                patch.object(httpx.AsyncClient, "post", new=AsyncMock(return_value=response)) as post,
                patch("app.main.notify_generation_complete", new=AsyncMock(side_effect=check_notification)) as notify,
            ):
                await process_generation_job(key, "request.docx", source, None)
                self.assertEqual(post.await_args.kwargs["headers"], {"X-Generation-Job-Id": key})
                self.assertEqual(notify.await_count, 1 if key == "successful" else 0)
            async with sessions() as db:
                job = await db.get(FormGenerationJob, key)
                self.assertEqual(job.document_data, source)
                self.assertEqual(len(job.form_ids), 2 if key == "successful" else 1)
                for form_id in job.form_ids:
                    draft = await db.get(Form, form_id)
                    self.assertEqual(draft.source_job_id, key)
                    self.assertEqual(draft.status, "pending_review")
                    workflow = await db.get(TemplateWorkflow, form_id)
                    self.assertEqual(workflow.signers[0]["role"] if workflow.signers else "", "Director" if key == "successful" else "")
                    self.assertEqual(workflow.validator_email, "reviewer@example.com" if key == "successful" else "")


if __name__ == "__main__":
    unittest.main()
