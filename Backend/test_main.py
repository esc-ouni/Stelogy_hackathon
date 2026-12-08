import asyncio
import os
import unittest
from datetime import UTC, datetime
from io import BytesIO
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
from zipfile import ZIP_DEFLATED, ZipFile

from fastapi import HTTPException
from sqlalchemy import inspect, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from fastapi.security import HTTPAuthorizationCredentials

from app.main import (
    app,
    as_generation_job_read,
    ConnectionManager,
    create_form_email_invitation,
    handle_generation_stream_event,
    health_check,
    is_valid_docx,
    migrate_sqlite_schema,
    request_invitation_code,
    submit_invited_form,
    update_invited_respondent_profile,
    validate_submission,
    verify_invitation_code,
)
from app.database import Base
from app.form_storage import (
    form_response_column_name,
    form_response_table,
    submission_filter_expression,
)
from app.invitations import hash_invitation_token, hash_verification_code
from app.models import Form, FormGenerationJob, HRUser
from app.schemas import (
    EmailInvitationCreate,
    FormStorageSchema,
    InvitationCodeVerify,
    RespondentProfileCreate,
    StorageFieldSchema,
    SubmissionCreate,
)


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
        self.assertIn("/api/health", {route.path for route in app.routes})
        self.assertEqual(asyncio.run(health_check()), {"status": "ok"})

    def test_clerk_hr_and_recipient_invitation_routes_are_available(self):
        routes = {route.path for route in app.routes}
        self.assertIn("/api/auth/me", routes)
        self.assertFalse(any("/api/employer" in route for route in routes))
        self.assertIn("/api/forms/{form_id}/email-invitations", routes)
        self.assertIn("/api/public/form-invitations/{token}/verify", routes)

    def test_generation_saves_every_validated_draft_before_notifying_its_owner(self):
        async def finish_generation():
            engine = create_async_engine("sqlite+aiosqlite:///:memory:")
            session_factory = async_sessionmaker(engine, expire_on_commit=False)
            manager = ConnectionManager()
            owner_socket = AsyncMock()
            other_socket = AsyncMock()
            try:
                async with engine.begin() as connection:
                    await connection.run_sync(Base.metadata.create_all)
                async with session_factory() as db:
                    db.add(HRUser(id="owner", email="owner@example.com"))
                    db.add(FormGenerationJob(
                        id="job",
                        owner_id="owner",
                        source_filename="forms.docx",
                        document_data=b"document",
                        status="processing",
                    ))
                    await db.commit()
                await manager.connect("owner", owner_socket)
                await manager.connect("other", other_socket)
                drafts = [
                    {"title": "Demande de congé", "fields": []},
                    {"title": "Remboursement de frais", "fields": []},
                ]

                async def check_saved_forms(notification):
                    ids = notification["job"]["form_ids"]
                    async with session_factory() as db:
                        job = await db.get(FormGenerationJob, "job")
                        self.assertEqual(job.status, "completed")
                        self.assertIsNone(job.document_data)
                        self.assertEqual(job.form_ids, ids)
                        self.assertEqual(job.form_id, ids[0])
                        saved_forms = [await db.get(Form, form_id) for form_id in ids]
                    self.assertEqual(
                        [form.title for form in saved_forms],
                        [draft["title"] for draft in drafts],
                    )
                    self.assertTrue(all(form.status == "pending_review" for form in saved_forms))
                    self.assertEqual(
                        notification["forms"],
                        [{"id": form.id, "title": form.title} for form in saved_forms],
                    )

                owner_socket.send_json.side_effect = check_saved_forms
                with (
                    patch("app.main.SessionLocal", session_factory),
                    patch("app.main.websocket_manager", manager),
                ):
                    with self.assertRaisesRegex(RuntimeError, "invalid form drafts"):
                        await handle_generation_stream_event(
                            "job", "result", {"forms": [drafts[0], {"title": "Invalid"}]},
                        )
                    async with session_factory() as db:
                        self.assertIsNone(await db.scalar(select(Form)))
                    owner_socket.send_json.assert_not_awaited()

                    self.assertTrue(await handle_generation_stream_event("job", "result", {"forms": drafts}))
                    self.assertTrue(await handle_generation_stream_event("job", "result", {"forms": drafts}))
                owner_socket.send_json.assert_awaited_once()
                other_socket.send_json.assert_not_awaited()
            finally:
                await engine.dispose()

        asyncio.run(finish_generation())

    def test_legacy_generation_job_exposes_its_original_form_id(self):
        job = FormGenerationJob(
            id="job",
            owner_id="owner",
            source_filename="form.docx",
            status="completed",
            form_id="form",
            created_at=datetime.now(UTC),
            updated_at=datetime.now(UTC),
        )
        self.assertEqual(as_generation_job_read(job).form_ids, ["form"])

    def test_invitation_tokens_are_hashed_and_codes_use_a_server_secret(self):
        invitation_token = "one-time-link-token"
        self.assertNotEqual(hash_invitation_token(invitation_token), invitation_token)
        with patch.dict(os.environ, {"INVITATION_CODE_SECRET": "x" * 32}):
            first_hash = hash_verification_code("12345678")
            self.assertEqual(first_hash, hash_verification_code("12345678"))
            self.assertNotEqual(first_hash, "12345678")
        with patch.dict(os.environ, {"INVITATION_CODE_SECRET": ""}):
            with self.assertRaises(RuntimeError):
                hash_verification_code("12345678")

    def test_invited_recipient_verifies_email_saves_profile_and_submits(self):
        async def submit_invited_response():
            engine = create_async_engine("sqlite+aiosqlite:///:memory:")
            session_factory = async_sessionmaker(engine, expire_on_commit=False)
            try:
                async with engine.begin() as connection:
                    await connection.run_sync(Base.metadata.create_all)
                async with session_factory() as db:
                    hr_user = HRUser(email="hr@example.com", clerk_user_id="clerk_user")
                    db.add(hr_user)
                    await db.flush()
                    form = Form(
                        owner_id=hr_user.id,
                        title="Contact details",
                        description="",
                        form_fields=[
                            {
                                "name": "contact_name",
                                "label": "Contact name",
                                "type": "text",
                                "required": True,
                                "options": [],
                                "placeholder": None,
                            }
                        ],
                        status="approved",
                    )
                    db.add(form)
                    await db.commit()
                    await db.refresh(form)

                    with patch.dict(os.environ, {"INVITATION_CODE_SECRET": "k" * 32}):
                        with patch("app.main.send_form_invitation") as invitation_email:
                            invitation = await create_form_email_invitation(
                                form.id,
                                EmailInvitationCreate(email="recipient@example.com"),
                                hr_user,
                                db,
                            )
                        raw_token = invitation_email.call_args.args[2]
                        with patch("app.main.send_verification_code") as verification_email:
                            await request_invitation_code(raw_token, db)
                        code = verification_email.call_args.args[2]
                        session = await verify_invitation_code(
                            raw_token,
                            InvitationCodeVerify(code=code),
                            db,
                        )
                        credentials = HTTPAuthorizationCredentials(
                            scheme="Bearer",
                            credentials=session.session_token,
                        )
                        await update_invited_respondent_profile(
                            raw_token,
                            RespondentProfileCreate(
                                first_name="Ada",
                                last_name="Lovelace",
                            ),
                            credentials,
                            db,
                        )
                        response = await submit_invited_form(
                            raw_token,
                            SubmissionCreate(responses={"contact_name": "Ada"}),
                            credentials,
                            db,
                        )
                    return invitation, session, response
            finally:
                await engine.dispose()

        invitation, session, response = asyncio.run(submit_invited_response())
        self.assertEqual(invitation.status, "sent")
        self.assertTrue(session.profile_required)
        self.assertEqual(response.respondent_type, "employer")
        self.assertEqual(response.respondent_first_name, "Ada")
        self.assertEqual(response.responses, {"contact_name": "Ada"})

    def test_docx_validation_rejects_non_docx_and_accepts_docx_package(self):
        self.assertFalse(is_valid_docx(b"not a Word document"))
        self.assertTrue(is_valid_docx(create_minimal_docx()))

    def test_submission_requires_fields_and_rejects_unknown_fields(self):
        form = SimpleNamespace(
            form_fields=[
                {"name": "full_name", "label": "Full name", "required": True},
            ],
            storage_schema=None,
        )

        validate_submission(form, {"full_name": "Ada"})
        with self.assertRaises(HTTPException) as missing_field:
            validate_submission(form, {})
        self.assertEqual(missing_field.exception.status_code, 422)

        with self.assertRaises(HTTPException) as unknown_field:
            validate_submission(form, {"full_name": "Ada", "unexpected": "value"})
        self.assertEqual(unknown_field.exception.status_code, 422)

    def test_sqlite_checkbox_filter_matches_an_exact_array_value(self):
        async def query_values():
            engine = create_async_engine("sqlite+aiosqlite:///:memory:")
            storage_field = StorageFieldSchema(
                name="languages",
                storage_type="text_array",
                filters=["contains"],
            )
            table = form_response_table(
                "d1f37702-31d4-4898-bf84-83d0837619bd",
                FormStorageSchema(fields=[storage_field]),
            )
            column_name = form_response_column_name(storage_field.name)
            try:
                async with engine.begin() as connection:
                    await connection.run_sync(table.create)
                    await connection.execute(
                        table.insert(),
                        [
                            {
                                "submission_id": "submission-1",
                                "respondent_type": "hr",
                                "submitted_at": datetime.now(UTC),
                                column_name: ["Alpha", "Beta"],
                            }
                        ],
                    )
                    exact_match = await connection.scalar(
                        select(table.c.submission_id).where(
                            submission_filter_expression(
                                table,
                                storage_field,
                                "contains",
                                ["Alpha"],
                            )
                        )
                    )
                    partial_match = await connection.scalar(
                        select(table.c.submission_id).where(
                            submission_filter_expression(
                                table,
                                storage_field,
                                "contains",
                                ["Al"],
                            )
                        )
                    )
                return exact_match, partial_match
            finally:
                await engine.dispose()

        self.assertEqual(
            asyncio.run(query_values()),
            ("submission-1", None),
        )

    def test_sqlite_migration_adds_clerk_and_storage_columns(self):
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
        self.assertIn("storage_schema", form_columns)
        self.assertIn("clerk_user_id", user_columns)
        self.assertIn("document_data", job_columns)
        self.assertIn("model_id", job_columns)
        self.assertIn("form_ids", job_columns)
        self.assertIn("invitation_id", submission_columns)
        self.assertIn("respondent_email", submission_columns)


if __name__ == "__main__":
    unittest.main()
