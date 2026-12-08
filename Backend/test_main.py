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
                    await connection.run_sync(migrate_sqlite_schema)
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
        for key, response in [("successful", httpx.Response(200, json={"forms": [result, result]})),
                              ("failed", httpx.Response(503, json={"detail": "Provider unavailable"}))]:
            with patch("app.main.SessionLocal", sessions), patch.object(httpx.AsyncClient, "post", new=AsyncMock(return_value=response)):
                await process_generation_job(key, "request.docx", source, None)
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
