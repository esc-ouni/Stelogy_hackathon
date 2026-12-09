import asyncio
import json
import os
import unittest
from base64 import b64decode, b64encode
from datetime import UTC, date, datetime
from io import BytesIO
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
from zipfile import ZIP_DEFLATED, ZipFile

import httpx
from fastapi import Depends, HTTPException, Request
from PIL import Image, ImageDraw
from pydantic import ValidationError
from sqlalchemy import inspect, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from fastapi.security import HTTPAuthorizationCredentials

from app.main import (
    app,
    as_generation_job_read,
    ConnectionManager,
    handle_generation_stream_event,
    health_check,
    is_valid_docx,
    migrate_sqlite_schema,
    read_generation_job,
    read_invited_form,
    request_invitation_code,
    submit_invited_form,
    update_invited_respondent_profile,
    validate_submission,
    verify_invitation_code,
)
from app.database import Base, get_db
from app.form_storage import (
    default_form_storage_schema,
    form_response_column_name,
    form_response_table,
    migrate_form_response_tables,
    submission_filter_expression,
)
from app.form_visibility import form_entry_fields
from app.invitations import (
    EmailConfigurationError,
    hash_invitation_token,
    hash_verification_code,
    send_form_invitation,
)
from app.models import Form, FormGenerationJob, FormInvitation, FormSubmission, HRUser, Respondent, SubmissionReview
from app.schemas import (
    FormContent,
    FormStorageSchema,
    InvitationCodeVerify,
    RespondentProfileCreate,
    StorageFieldSchema,
    SubmissionCreate,
)
from app.security import get_clerk_hr_user, get_current_user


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


def signature_png(color: str = "black") -> str:
    image = Image.new("RGBA", (80, 40))
    ImageDraw.Draw(image).line((10, 25, 30, 8, 55, 24), fill=color, width=3)
    output = BytesIO()
    image.save(output, format="PNG")
    return b64encode(output.getvalue()).decode("ascii")


class BackendTests(unittest.TestCase):
    def test_api_health_route_is_available(self):
        self.assertIn("/api/health", app.openapi()["paths"])
        self.assertEqual(asyncio.run(health_check()), {"status": "ok"})

    def test_clerk_hr_and_recipient_invitation_routes_are_available(self):
        routes = app.openapi()["paths"]
        self.assertIn("/api/auth/me", routes)
        self.assertFalse(any("/api/employer" in route for route in routes))
        self.assertIn("/api/forms/{form_id}/email-invitations", routes)
        self.assertIn("/api/public/form-invitations/{token}/verify", routes)

    def test_existing_admin_account_must_still_use_the_configured_verified_address(self):
        async def verify():
            account = HRUser(email="admin@example.com", clerk_user_id="admin-clerk")
            db = SimpleNamespace(scalar=AsyncMock(return_value=account))
            with (
                patch("app.security.ADMIN_EMAILS", {"admin@example.com"}),
                patch("app.security._decode_clerk_session_token", return_value={"sub": "admin-clerk"}),
                patch("app.security._get_verified_clerk_email", return_value="changed@example.com"),
                self.assertRaises(HTTPException) as denied,
            ):
                await get_clerk_hr_user("clerk-token", db)
            self.assertEqual(denied.exception.status_code, 403)

        asyncio.run(verify())

    def test_admin_approval_unlocks_published_forms_without_granting_admin_access(self):
        async def exercise_roles():
            engine = create_async_engine("sqlite+aiosqlite:///:memory:")
            sessions = async_sessionmaker(engine, expire_on_commit=False)

            async def test_db():
                async with sessions() as db:
                    yield db

            async def signed_in_user(request: Request, db=Depends(get_db)):
                return await db.get(HRUser, accounts[request.headers["x-test-user"]])

            try:
                async with engine.begin() as connection:
                    await connection.run_sync(Base.metadata.create_all)
                async with sessions.begin() as db:
                    admin = HRUser(email="admin@example.com", clerk_user_id="admin-clerk")
                    hr = HRUser(email="hr@example.com", clerk_user_id="hr-clerk")
                    other = HRUser(email="other@example.com", clerk_user_id="other-clerk", access_status="approved")
                    db.add_all([admin, hr, other])
                    await db.flush()
                    accounts = {"admin": admin.id, "hr": hr.id, "other": other.id}
                    original = Form(owner_id=admin.id, title="Original", status="approved", form_fields=[])
                    draft = Form(owner_id=admin.id, title="Draft", form_fields=[])
                    db.add_all([original, draft])
                    await db.flush()
                    current = Form(
                        owner_id=admin.id, title="Published form", status="approved",
                        previous_version_id=original.id, version=2, form_fields=[],
                    )
                    db.add(current)
                    await db.flush()
                    await migrate_form_response_tables(db)

                with (
                    patch("app.security.ADMIN_EMAILS", {"admin@example.com"}),
                    patch.dict(app.dependency_overrides, {get_db: test_db, get_current_user: signed_in_user}),
                ):
                    async with httpx.AsyncClient(
                        transport=httpx.ASGITransport(app=app), base_url="http://test",
                        headers={"x-test-user": "hr"},
                    ) as client:
                        admin_headers = {"x-test-user": "admin"}
                        account_path = "/api/admin/hr-accounts"
                        decision_path = f"{account_path}/{hr.id}/decision"
                        old_link = f"/api/validforms/{original.id}"
                        post_url = f"/api/forms/{current.id}/submissions/hr"
                        me = (await client.get("/api/auth/me")).json()
                        self.assertEqual((me["role"], me["access_status"]), ("hr", "pending"))
                        self.assertEqual((await client.get("/api/validforms")).status_code, 403)
                        self.assertEqual((await client.get(old_link)).status_code, 403)
                        self.assertEqual((await client.post(post_url, json={"responses": {}})).status_code, 403)
                        self.assertEqual(
                            (await client.post(decision_path, json={"decision": "approved"})).status_code, 403
                        )

                        admin_me = (await client.get("/api/auth/me", headers=admin_headers)).json()
                        self.assertEqual((admin_me["role"], admin_me["access_status"]), ("admin", "approved"))
                        visible = (await client.get(account_path, headers=admin_headers)).json()
                        self.assertEqual({account["id"] for account in visible}, {hr.id, other.id})
                        decision = await client.post(
                            decision_path, headers=admin_headers, json={"decision": "approved"}
                        )
                        self.assertEqual(decision.status_code, 200, decision.text)

                        catalog = (await client.get("/api/validforms")).json()
                        self.assertEqual([form["id"] for form in catalog], [current.id])
                        self.assertEqual(catalog[0]["url"], f"/validforms/{current.id}")
                        copied_link = (await client.get(old_link)).json()
                        self.assertEqual(copied_link["submission_url"], post_url)
                        self.assertEqual(copied_link["version"], 2)
                        self.assertNotIn("reviewer_email", copied_link)
                        self.assertEqual((await client.get(f"/api/validforms/{draft.id}")).status_code, 404)
                        self.assertEqual((await client.get("/api/forms")).status_code, 403)
                        self.assertEqual((await client.get("/api/ai/models")).status_code, 403)
                        self.assertEqual((await client.get(f"/api/forms/{current.id}/submissions")).status_code, 403)

                        response = await client.post(post_url, json={"responses": {}})
                        self.assertEqual(response.status_code, 201, response.text)
                        own = (await client.get("/api/my-submissions")).json()
                        self.assertEqual([submission["id"] for submission in own], [response.json()["id"]])
                        self.assertEqual((await client.get("/api/my-submissions", headers={"x-test-user": "other"})).json(), [])
                        role_path = f"{account_path}/{other.id}/role"
                        self.assertEqual((await client.put(role_path, json={"role": "af"})).status_code, 403)
                        role_update = await client.put(role_path, headers=admin_headers, json={"role": "af"})
                        self.assertEqual(role_update.json()["role"], "af")
                        af_headers = {"x-test-user": "other"}
                        self.assertEqual((await client.get("/api/validforms", headers=af_headers)).status_code, 403)
                        self.assertEqual((await client.post(post_url, headers=af_headers, json={"responses": {}})).status_code, 403)
                        queue = (await client.get("/api/submission-reviews", headers=af_headers)).json()
                        self.assertEqual([item["submission_id"] for item in queue], [response.json()["id"]])
                async with sessions() as db:
                    approved = await db.get(HRUser, hr.id)
                    self.assertEqual(approved.access_decided_by_id, admin.id)
            finally:
                await engine.dispose()

        asyncio.run(exercise_roles())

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

                async def check_notification(notification):
                    if notification["type"] == "progress":
                        async with session_factory() as db:
                            snapshot = await read_generation_job("job", HRUser(id="owner"), db)
                        self.assertEqual(snapshot.status, "processing")
                        self.assertEqual(snapshot.progress_steps[-1], notification["message"])
                        self.assertEqual(snapshot.model_dump(mode="json"), notification["job"])
                        return
                    ids = notification["job"]["form_ids"]
                    async with session_factory() as db:
                        job = await db.get(FormGenerationJob, "job")
                        self.assertEqual(job.status, "completed")
                        self.assertIsNone(job.document_data)
                        self.assertEqual(job.form_ids, ids)
                        self.assertEqual(job.form_id, ids[0])
                        self.assertEqual(job.progress_steps, ["Generating form 1 of 2.", "Saving drafts for review."])
                        saved_forms = [await db.get(Form, form_id) for form_id in ids]
                    self.assertEqual(
                        [form.title for form in saved_forms],
                        [draft["title"] for draft in drafts],
                    )
                    self.assertTrue(all(form.status == "pending_review" for form in saved_forms))
                    self.assertTrue(all(form.storage_schema == {"fields": []} for form in saved_forms))
                    self.assertEqual(
                        notification["forms"],
                        [{"id": form.id, "title": form.title} for form in saved_forms],
                    )

                owner_socket.send_json.side_effect = check_notification
                with (
                    patch("app.main.SessionLocal", session_factory),
                    patch("app.main.websocket_manager", manager),
                    patch(
                        "app.main.generate_form_storage_schema",
                        side_effect=lambda form: default_form_storage_schema(form.form_fields),
                    ) as storage_ai,
                ):
                    with self.assertRaisesRegex(RuntimeError, "invalid form drafts"):
                        await handle_generation_stream_event(
                            "job", "result", {"forms": [drafts[0], {"title": "Invalid"}]},
                        )
                    async with session_factory() as db:
                        self.assertIsNone(await db.scalar(select(Form)))
                    owner_socket.send_json.assert_not_awaited()

                    self.assertFalse(await handle_generation_stream_event(
                        "job", "progress", {"message": "Generating form 1 of 2."},
                    ))
                    self.assertTrue(await handle_generation_stream_event("job", "result", {"forms": drafts}))
                    self.assertTrue(await handle_generation_stream_event("job", "result", {"forms": drafts}))
                    self.assertEqual(storage_ai.await_count, 2)
                self.assertEqual(
                    [call.args[0]["type"] for call in owner_socket.send_json.await_args_list],
                    ["progress", "progress", "job_update"],
                )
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
        snapshot = as_generation_job_read(job)
        self.assertEqual(snapshot.form_ids, ["form"])
        self.assertEqual(snapshot.progress_steps, [])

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

    def test_invitation_reports_missing_mail_settings(self):
        with (
            patch.dict(os.environ, {"MAIL_SERVER": "", "MAIL_FROM": ""}),
            self.assertRaisesRegex(EmailConfigurationError, "MAIL_SERVER and MAIL_FROM"),
        ):
            asyncio.run(send_form_invitation("recipient@example.com", "Training request", "test-token"))

    def test_invitation_sends_plain_text_with_fastapi_mail(self):
        settings = {
            "MAIL_SERVER": "smtp.example.com",
            "MAIL_FROM": "hr@example.com",
            "MAIL_PORT": "587",
            "MAIL_USERNAME": "mailer",
            "MAIL_PASSWORD": "test-key",
            "MAIL_STARTTLS": "true",
            "MAIL_SSL_TLS": "false",
            "PUBLIC_APP_URL": "https://forms.example.com",
        }
        with patch.dict(os.environ, settings), patch("app.invitations.FastMail") as mailer:
            send_message = AsyncMock()
            mailer.return_value.send_message = send_message
            asyncio.run(send_form_invitation("recipient@example.com", "Training request", "test-token"))
        config = mailer.call_args.args[0]
        self.assertEqual(config.MAIL_SERVER, "smtp.example.com")
        self.assertEqual(config.MAIL_PORT, 587)
        self.assertTrue(config.MAIL_STARTTLS)
        self.assertTrue(config.USE_CREDENTIALS)
        self.assertTrue(config.VALIDATE_CERTS)
        send_message.assert_awaited_once()
        message = send_message.call_args.args[0]
        self.assertEqual(message.subject, "Form invitation: Training request")
        self.assertEqual([recipient.email for recipient in message.recipients], ["recipient@example.com"])
        self.assertEqual(message.subtype.value, "plain")
        self.assertIn("https://forms.example.com/respond/test-token", message.body)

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
                    await migrate_form_response_tables(db)
                    await db.commit()

                    with patch.dict(os.environ, {"INVITATION_CODE_SECRET": "k" * 32}):
                        respondent = Respondent(email="recipient@example.com")
                        db.add(respondent)
                        await db.flush()
                        raw_token = "legacy-invitation-token"
                        invitation = FormInvitation(
                            form_id=form.id,
                            respondent_id=respondent.id,
                            token_hash=hash_invitation_token(raw_token),
                        )
                        db.add(invitation)
                        await db.commit()
                        original_status = invitation.status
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
                        public_form = await read_invited_form(raw_token, credentials, db)
                        self.assertEqual(public_form.submission_url, app.url_path_for(
                            "submit_invited_form", token=raw_token
                        ))
                        response = await submit_invited_form(
                            raw_token,
                            SubmissionCreate(responses={"contact_name": "Ada"}),
                            credentials,
                            db,
                        )
                    table = form_response_table(form.id, FormStorageSchema.model_validate(form.storage_schema))
                    answer = table.c[form_response_column_name("contact_name")]
                    self.assertEqual(await db.scalar(select(answer)), "Ada")
                    return original_status, session, response
            finally:
                await engine.dispose()

        original_status, session, response = asyncio.run(submit_invited_response())
        self.assertEqual(original_status, "sent")
        self.assertTrue(session.profile_required)
        self.assertEqual(response.respondent_type, "employer")
        self.assertEqual(response.respondent_first_name, "Ada")
        self.assertEqual(response.responses, {"contact_name": "Ada"})

    def test_hr_invitation_requires_code_for_the_completed_draft_and_assigns_hr_review(self):
        async def submit_and_review():
            engine = create_async_engine("sqlite+aiosqlite:///:memory:")
            sessions = async_sessionmaker(engine, expire_on_commit=False)

            async def test_db():
                async with sessions() as db:
                    yield db

            async def test_user(request: Request):
                return accounts[request.headers["x-test-user"]]

            try:
                async with engine.begin() as conn:
                    await conn.run_sync(Base.metadata.create_all)
                async with sessions.begin() as db:
                    accounts = {
                        role: HRUser(email=f"{role}@example.com", access_status=access)
                        for role, access in (("owner", "approved"), ("sender", "approved"), ("other", "approved"), ("pending", "pending"))
                    }
                    accounts["finance"] = HRUser(email="finance@example.com", role="af", access_status="approved")
                    db.add_all(accounts.values())
                    await db.flush()
                    form = Form(
                        owner_id=accounts["owner"].id, title="Training request", status="approved",
                        reviewer_email=accounts["owner"].email,
                        form_fields=[{"name": "course", "label": "Course", "type": "text", "required": True}],
                    )
                    db.add(form)
                    await db.flush()
                    await migrate_form_response_tables(db)

                with (
                    patch.dict(app.dependency_overrides, {get_db: test_db, get_current_user: test_user}),
                    patch.dict(os.environ, {"INVITATION_CODE_SECRET": "k" * 32}),
                    patch("app.main.send_form_invitation") as invitation_mail,
                    patch("app.main.send_verification_code") as code_mail,
                    patch("app.main.new_verification_code", return_value="12345678"),
                    patch("app.reviews.send_review_invitation") as review_mail,
                ):
                    async with httpx.AsyncClient(
                        transport=httpx.ASGITransport(app=app), base_url="http://test",
                    ) as client:
                        sender = {"x-test-user": "sender"}
                        other = {"x-test-user": "other"}
                        invitations = f"/api/forms/{form.id}/email-invitations"
                        email = {"email": "recipient@example.com"}
                        unauthorized = await client.post(invitations, headers={"x-test-user": "pending"}, json=email)
                        self.assertEqual(unauthorized.status_code, 403, unauthorized.text)
                        sent = await client.post(invitations, headers=sender, json=email)
                        self.assertEqual(sent.status_code, 201, sent.text)
                        self.assertEqual(invitation_mail.call_args.args[0], email["email"])
                        prefix = f"/api/public/form-invitations/{invitation_mail.call_args.args[2]}"
                        self.assertEqual((await client.get(invitations, headers=other)).json(), [])
                        blank = await client.get(f"{prefix}/blank-form")
                        self.assertEqual(blank.status_code, 200, blank.text)
                        self.assertEqual(blank.json()["fields"][0]["label"], "Course")
                        complete = blank.json()["submission_url"]
                        self.assertEqual((await client.post(f"{prefix}/request-code")).status_code, 422)
                        code_mail.assert_not_called()
                        draft = {
                            "first_name": "Ada", "last_name": "Lovelace", "phone": "+33 6 12 34 56 78",
                            "responses": {"course": "First aid"}, "signature_png": signature_png(),
                        }
                        invalid = await client.post(f"{prefix}/request-code", json={**draft, "signature_png": "not-png"})
                        self.assertEqual(invalid.status_code, 422, invalid.text)
                        code_mail.assert_not_called()
                        requested = await client.post(f"{prefix}/request-code", json=draft)
                        self.assertEqual(requested.status_code, 200, requested.text)
                        code_mail.assert_called_once_with(email["email"], "Training request", "12345678")
                        self.assertEqual((await client.get("/api/submission-reviews", headers=sender)).json(), [])
                        self.assertEqual(
                            (await client.post(f"{prefix}/verify", json={"code": "12345678"})).status_code, 409
                        )
                        wrong = await client.post(complete, json={"draft": draft, "code": "00000000"})
                        self.assertEqual(wrong.status_code, 401, wrong.text)
                        changed = await client.post(
                            complete, json={"draft": {**draft, "responses": {"course": "Different"}}, "code": "12345678"}
                        )
                        self.assertEqual(changed.status_code, 409, changed.text)
                        changed_phone = await client.post(
                            complete, json={"draft": {**draft, "phone": "+33 6 00 00 00 00"}, "code": "12345678"}
                        )
                        self.assertEqual(changed_phone.status_code, 409, changed_phone.text)
                        changed_signature = await client.post(
                            complete, json={"draft": {**draft, "signature_png": signature_png("red")}, "code": "12345678"}
                        )
                        self.assertEqual(changed_signature.status_code, 409, changed_signature.text)
                        accepted = await client.post(complete, json={"draft": draft, "code": "12345678"})
                        self.assertEqual(accepted.status_code, 201, accepted.text)
                        receipt = accepted.json()
                        submission_id = receipt["submission_id"]
                        review_mail.assert_called_once_with("sender@example.com", submission_id)
                        repeated = await client.post(complete, json={"draft": draft, "code": "12345678"})
                        self.assertEqual(repeated.status_code, 409, repeated.text)
                        listed = (await client.get(invitations, headers=sender)).json()
                        self.assertEqual(listed[0]["review_submission_id"], submission_id)
                        review_url = f"/api/submission-reviews/{submission_id}"
                        self.assertEqual((await client.get(review_url, headers=other)).status_code, 404)
                        review_detail = (await client.get(review_url, headers=sender)).json()
                        self.assertEqual(review_detail["responses"], draft["responses"])
                        with Image.open(BytesIO(b64decode(review_detail["signature_png"]))) as image:
                            self.assertEqual(image.format, "PNG")
                            self.assertLess(image.width, 80)
                        inbox = "/api/submission-reviews"
                        self.assertEqual((await client.get(inbox, headers=other)).json(), [])
                        pending = (await client.get(inbox, headers=sender)).json()[0]
                        self.assertEqual(pending["respondent_name"], "Ada Lovelace")
                        self.assertEqual(pending["respondent_email"], email["email"])
                        self.assertEqual(pending["respondent_phone"], draft["phone"])
                        self.assertIsNone(pending["approved_at"])
                        self.assertNotIn("signature_png", pending)
                        self.assertIsNotNone(datetime.fromisoformat(pending["submitted_at"]).tzinfo)
                        decision = await client.post(f"{review_url}/decision", headers=sender, json={"decision": "approved"})
                        self.assertEqual(decision.status_code, 200, decision.text)
                        self.assertEqual(decision.json()["status"], "pending")
                        self.assertEqual((decision.json()["hr_status"], decision.json()["af_status"]), ("approved", "pending"))
                        self.assertFalse(decision.json()["can_decide"])
                        self.assertIsNone(decision.json()["approved_at"])
                        repeat = await client.post(f"{review_url}/decision", headers=sender, json={"decision": "approved"})
                        self.assertEqual(repeat.status_code, 409)
                        status_path = f"{prefix}/submission-status"
                        status_headers = {"Authorization": f"Bearer {receipt['session_token']}"}
                        self.assertEqual((await client.get(status_path, headers=status_headers)).json()["review"]["status"], "pending")
                        finance_headers = {"x-test-user": "finance"}
                        finance_review = await client.get(review_url, headers=finance_headers)
                        self.assertTrue(finance_review.json()["can_decide"])
                        self.assertEqual((await client.post(invitations, headers=finance_headers, json=email)).status_code, 403)
                        decision = await client.post(f"{review_url}/decision", headers=finance_headers, json={"decision": "approved"})
                        self.assertEqual(decision.status_code, 200, decision.text)
                        self.assertEqual((decision.json()["status"], decision.json()["af_status"]), ("approved", "approved"))
                        approved = (await client.get(inbox, headers=sender)).json()[0]
                        self.assertIsNotNone(approved["approved_at"])
                        self.assertEqual(approved["approved_at"], decision.json()["decided_at"])
                        tracking = await client.get(
                            f"{prefix}/submission-status", headers={"Authorization": f"Bearer {receipt['session_token']}"}
                        )
                        self.assertEqual(tracking.json()["review"]["status"], "approved")
            finally:
                await engine.dispose()

        asyncio.run(submit_and_review())

    def test_docx_validation_rejects_non_docx_and_accepts_docx_package(self):
        self.assertFalse(is_valid_docx(b"not a Word document"))
        self.assertTrue(is_valid_docx(create_minimal_docx()))

    def test_submission_requires_fields_and_rejects_unknown_fields(self):
        form = SimpleNamespace(
            title="Test form",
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

    def test_submission_requires_only_active_branches_and_rejects_hidden_answers(self):
        fields = [
            {"name": "employee", "label": "Salarié", "type": "text", "required": True},
            {"name": "request", "label": "Nature de la demande", "type": "checkbox", "required": True,
             "options": ["Fonctions", "Télétravail"]},
            {"name": "contract", "label": "Nouveau contrat", "type": "select", "required": True,
             "options": ["CDD", "CDI"], "visible_when": {"field": "request", "values": ["Fonctions"]}},
            {"name": "duration", "label": "Durée du CDD", "type": "text", "required": True,
             "visible_when": {"field": "contract", "values": ["CDD"]}},
            {"name": "days", "label": "Jours de télétravail", "type": "number", "required": True,
             "visible_when": {"field": "request", "values": ["Télétravail"]}},
        ]
        form_data = FormContent(title="Demande", description="", fields=fields)
        form = SimpleNamespace(title="Demande", form_fields=[field.model_dump() for field in form_data.fields], storage_schema=None)
        validate_submission(form, {"employee": "Ada", "request": ["Télétravail"], "days": 2})
        validate_submission(form, {"employee": "Ada", "request": ["Fonctions", "Télétravail"], "contract": "CDD", "duration": "6 mois", "days": 2})
        with self.assertRaisesRegex(HTTPException, "Durée du CDD"):
            validate_submission(form, {"employee": "Ada", "request": ["Fonctions"], "contract": "CDD"})
        with self.assertRaisesRegex(HTTPException, "apply to the selected choices"):
            validate_submission(form, {"employee": "Ada", "request": ["Télétravail"], "contract": "CDD", "duration": "6 mois", "days": 2})
        with self.assertRaisesRegex(ValidationError, "earlier choice field"):
            FormContent(title="Demande", description="", fields=[*fields[:1], fields[3], *fields[1:3]])
        with self.assertRaisesRegex(ValidationError, "must use options"):
            FormContent(title="Demande", description="", fields=[*fields[:4], {**fields[4], "visible_when": {"field": "request", "values": ["Unknown"]}}])

    def test_existing_rh8_checkboxes_control_their_own_sections(self):
        title = "Rh8 - Formulaire de demande de modification de situation"
        sections = [
            ("salary", "Evolution de salaire", "amount"),
            ("job", "Fonctions :", "position"),
            ("location", "Lieu de travail", "new_location"),
            ("remote", "Télétravail :", "remote_days"),
        ]
        for explicit_options in (False, True):
            with self.subTest(explicit_options=explicit_options):
                fields = [{"name": "employee", "label": "Salarié", "type": "text"}]
                for name, label, dependent in sections:
                    fields.extend([
                        {"name": name, "label": label, "type": "checkbox", "options": [label] if explicit_options else []},
                        {"name": dependent, "label": dependent, "type": "text", "required": True},
                    ])
                fields.append({"name": "date", "label": "Date du changement", "type": "date"})
                form = SimpleNamespace(title=title, form_fields=fields, storage_schema=None)
                entry_fields = form_entry_fields(title, fields)
                self.assertEqual([field["name"] for field in entry_fields[:5]], ["employee", "salary", "job", "location", "remote"])
                self.assertIsNone(entry_fields[-1].get("visible_when"))
                self.assertTrue(all("visible_when" not in field for field in fields))
                FormContent(title=title, fields=entry_fields)

                chosen = ["Télétravail :"] if explicit_options else True
                validate_submission(form, {"remote": chosen, "remote_days": "2"})
                with self.assertRaisesRegex(HTTPException, "Please answer required fields: remote_days"):
                    validate_submission(form, {"remote": chosen})
                old_draft = {"remote": chosen, "remote_days": "2", "amount": "10", "position": "A", "new_location": "B"}
                with self.assertRaisesRegex(HTTPException, "apply to the selected choices"):
                    validate_submission(form, old_draft)
                validate_submission(form, old_draft, verified_draft=True)

        self.assertIs(form_entry_fields("Unrelated form", fields), fields)
        saved = [{**field, "visible_when": None} for field in fields]
        self.assertIs(form_entry_fields(title, saved), saved)

    def test_template_review_and_republication_preserve_existing_responses_and_invitations(self):
        async def submit_hr_response():
            engine = create_async_engine("sqlite+aiosqlite:///:memory:")
            sessions = async_sessionmaker(engine, expire_on_commit=False)

            async def test_db():
                async with sessions() as db:
                    yield db

            async def test_user(request: Request):
                return sender if request.headers.get("x-test-user") == "hr" else owner

            try:
                async with engine.begin() as connection:
                    await connection.run_sync(Base.metadata.create_all)
                async with sessions.begin() as db:
                    owner = HRUser(email="admin@example.com")
                    sender = HRUser(email="hr@example.com", access_status="approved")
                    db.add_all([owner, sender])
                    await db.flush()
                    form = Form(
                        owner_id=owner.id,
                        title="Hours worked",
                        form_fields=[{
                            "name": "hours",
                            "label": "Hours",
                            "type": "number",
                            "required_status": "undetermined",
                            "requirement_basis": "uncertain",
                            "requirement_source": "Extrait du document Word",
                        }],
                    )
                    db.add(form)

                with (
                    patch.dict(app.dependency_overrides, {get_db: test_db, get_current_user: test_user}),
                    patch("app.reviews.send_review_invitation") as review_mail,
                    patch("app.security.ADMIN_EMAILS", {"admin@example.com"}),
                ):
                    async with httpx.AsyncClient(
                        transport=httpx.ASGITransport(app=app), base_url="http://test"
                    ) as client:
                        path = f"/api/forms/{form.id}"
                        workspace_path = f"/validforms/{form.id}"
                        hr_headers = {"x-test-user": "hr"}
                        invitations = f"{path}/email-invitations"
                        recipient = {"email": "recipient@example.com"}
                        draft = (await client.get(path)).json()
                        self.assertEqual(draft["fields"][0]["required_status"], "undetermined")
                        self.assertIsNone(draft["published_url"])
                        self.assertEqual((await client.get(f"/api{workspace_path}", headers=hr_headers)).status_code, 404)
                        self.assertEqual(
                            (await client.post(invitations, headers=hr_headers, json=recipient)).status_code, 404
                        )
                        blocked = await client.post(f"{path}/approve")
                        self.assertEqual(blocked.status_code, 422, blocked.text)
                        draft["fields"][0]["required_status"] = "required"
                        checked = (await client.put(f"{path}/draft", json=draft)).json()
                        without_reviewer = await client.post(f"{path}/approve")
                        self.assertEqual(without_reviewer.status_code, 422, without_reviewer.text)
                        self.assertIn("reviewer email", without_reviewer.json()["detail"])
                        draft["draft_revision"] = checked["draft_revision"]
                        draft["reviewer_email"] = "reviewer@example.com"
                        edited = await client.put(f"{path}/draft", json=draft)
                        self.assertEqual(edited.status_code, 200, edited.text)
                        self.assertEqual(
                            edited.json()["fields"][0]["requirement_source"], "Extrait du document Word"
                        )
                        stale = await client.put(f"{path}/draft", json=draft)
                        self.assertEqual(stale.status_code, 409, stale.text)
                        with patch("app.main.httpx.AsyncClient.post", side_effect=httpx.ConnectError("Service offline")):
                            approval = await client.request("POST", f"{path}/approve")
                        self.assertEqual(approval.status_code, 200, approval.text)
                        approved_form = approval.json()
                        self.assertEqual(approved_form["published_url"], workspace_path)
                        live = await client.get(f"/api{approved_form['published_url']}", headers=hr_headers)
                        self.assertEqual(live.status_code, 200, live.text)
                        self.assertEqual(live.json()["invitations_url"], invitations)
                        url = live.json()["submission_url"]
                        self.assertEqual(url, approved_form["submission_url"])
                        missing = await client.post(url, json={"responses": {}})
                        self.assertEqual(missing.status_code, 422, missing.text)
                        rejected = await client.post(url, json={"responses": {"hours": "many"}})
                        self.assertEqual(rejected.status_code, 422, rejected.text)
                        saved = await client.post(url, headers=hr_headers, json={"responses": {"hours": "3.5"}})
                        self.assertEqual(saved.status_code, 201, saved.text)

                        with (
                            patch.dict(os.environ, {"INVITATION_CODE_SECRET": "x" * 32}),
                            patch("app.main.send_form_invitation") as invitation_mail,
                        ):
                            denied = await client.post(invitations, json=recipient)
                            self.assertEqual(denied.status_code, 403, denied.text)
                            invitation_mail.assert_not_called()
                            invited = await client.post(invitations, headers=hr_headers, json=recipient)
                        self.assertEqual(invited.status_code, 201, invited.text)
                        invitation_mail.assert_awaited_once()
                        raw_token = invitation_mail.call_args.args[2]
                        new_draft = (await client.post(f"{path}/revisions")).json()
                        self.assertEqual(new_draft["version"], 2)
                        self.assertEqual(new_draft["previous_version_id"], form.id)
                        same_draft = (await client.post(f"{path}/revisions")).json()
                        self.assertEqual(new_draft["id"], same_draft["id"])
                        self.assertEqual((await client.get(path)).json()["submission_url"], url)
                        new_path = f"/api/forms/{new_draft['id']}"
                        new_draft["title"] = "Hours worked (revised)"
                        new_draft["reviewer_email"] = "new-reviewer@example.com"
                        new_draft["fields"][0]["label"] = "Weekly hours"
                        new_draft["fields"][0]["required_status"] = "optional"
                        edit = await client.put(f"{new_path}/draft", json=new_draft)
                        self.assertEqual(edit.status_code, 200, edit.text)
                        outdated = await client.post(f"{new_path}/approve?draft_revision=0")
                        self.assertEqual(outdated.status_code, 409, outdated.text)
                        with patch("app.main.httpx.AsyncClient.post", side_effect=httpx.ConnectError("Service offline")):
                            published = await client.request(
                                "POST", f"{new_path}/approve?draft_revision={edit.json()['draft_revision']}"
                            )
                        self.assertEqual(published.status_code, 200, published.text)
                        self.assertEqual(published.json()["fields"][0]["label"], "Weekly hours")
                        archive = (await client.get(path)).json()
                        self.assertTrue(archive["superseded"])
                        self.assertTrue(archive["fields"][0]["required"])
                        self.assertEqual(archive["fields"][0]["label"], "Hours")
                        self.assertEqual(archive["reviewer_email"], "reviewer@example.com")
                        self.assertIsNone(archive["submission_url"])
                        archived_submissions = (await client.get(f"{path}/submissions")).json()
                        self.assertEqual(archived_submissions[0]["id"], saved.json()["id"])
                        invitation_path = f"/api/public/form-invitations/{raw_token}"
                        old_link = await client.get(invitation_path)
                        self.assertEqual(old_link.json()["form_title"], "Hours worked")
                        old_form = await client.get(f"{invitation_path}/blank-form")
                        self.assertEqual(old_form.status_code, 200, old_form.text)
                        public_field = old_form.json()["fields"][0]
                        self.assertEqual(public_field["label"], "Hours")
                        self.assertTrue(public_field["required"])
                        self.assertNotIn("requirement_source", public_field)
                        response_draft = {
                            "first_name": "Ada", "last_name": "Lovelace", "responses": {"hours": "4"},
                        }
                        with (
                            patch.dict(os.environ, {"INVITATION_CODE_SECRET": "x" * 32}),
                            patch("app.main.send_verification_code") as code_mail,
                        ):
                            requested = await client.post(f"{invitation_path}/request-code", json=response_draft)
                            self.assertEqual(requested.status_code, 200, requested.text)
                            code = code_mail.call_args.args[2]
                            invited_response = await client.post(
                                old_form.json()["submission_url"], json={"draft": response_draft, "code": code}
                            )
                        self.assertEqual(invited_response.status_code, 201, invited_response.text)
                        recipient_auth = {"Authorization": f"Bearer {invited_response.json()['session_token']}"}
                        status = await client.get(f"{invitation_path}/submission-status", headers=recipient_auth)
                        self.assertEqual(status.json()["review"]["status"], "pending")
                        blocked = await client.post(url, json={"responses": {"hours": "2"}})
                        self.assertEqual(blocked.status_code, 409, blocked.text)
                        blocked = await client.post(
                            invitations, headers=hr_headers, json={"email": "another@example.com"}
                        )
                        self.assertEqual(blocked.status_code, 409, blocked.text)
                        new_response = await client.post(published.json()["submission_url"], json={"responses": {}})
                        self.assertEqual(new_response.status_code, 201, new_response.text)
                        self.assertEqual(
                            [call.args[0] for call in review_mail.call_args_list],
                            ["reviewer@example.com", "hr@example.com", "new-reviewer@example.com"],
                        )

                async with sessions() as db:
                    table = form_response_table(
                        form.id, FormStorageSchema.model_validate(approved_form["storage_schema"])
                    )
                    hours = table.c[form_response_column_name("hours")]
                    self.assertEqual(set((await db.scalars(select(hours))).all()), {3.5, 4})
                    self.assertEqual(
                        set((await db.scalars(select(FormSubmission.id))).all()),
                        {saved.json()["id"], invited_response.json()["submission_id"], new_response.json()["id"]},
                    )
            finally:
                await engine.dispose()

        asyncio.run(submit_hr_response())

    def test_only_the_assigned_reviewer_can_decide_on_a_submitted_response(self):
        async def review_submission():
            engine = create_async_engine("sqlite+aiosqlite:///:memory:")
            sessions = async_sessionmaker(engine, expire_on_commit=False)

            async def test_db():
                async with sessions() as db:
                    yield db

            async def test_user(request: Request):
                return accounts[request.headers["x-test-user"]]

            try:
                async with engine.begin() as connection:
                    await connection.run_sync(Base.metadata.create_all)
                async with sessions.begin() as db:
                    accounts = {
                        role: HRUser(email=f"{role}@example.com", access_status="approved")
                        for role in ("owner", "reviewer", "other")
                    }
                    accounts["finance"] = HRUser(email="finance@example.com", role="af", access_status="approved")
                    db.add_all(accounts.values())
                    await db.flush()
                    form = Form(
                        owner_id=accounts["owner"].id,
                        title="Request for training",
                        status="approved",
                        reviewer_email=accounts["reviewer"].email,
                        form_fields=[
                            {"name": "course", "label": "Course", "type": "text"},
                            {"name": "phone", "label": "Phone number", "type": "phone"},
                        ],
                    )
                    db.add(form)
                    await db.flush()
                    await migrate_form_response_tables(db)
                with (
                    patch.dict(app.dependency_overrides, {get_db: test_db, get_current_user: test_user}),
                    patch("app.reviews.send_review_invitation") as invitation,
                    patch("app.reviews.send_review_rejection") as rejection,
                    patch("app.security.ADMIN_EMAILS", {"owner@example.com"}),
                ):
                    async with httpx.AsyncClient(
                        transport=httpx.ASGITransport(app=app), base_url="http://test",
                        headers={"x-test-user": "owner"},
                    ) as client:
                        form_path = f"/api/forms/{form.id}"
                        answers = {"course": "First aid", "phone": "+33 6 12 34 56 78"}
                        submitted = await client.post(
                            f"{form_path}/submissions/hr", json={"responses": answers, "signature_png": signature_png()}
                        )
                        self.assertEqual(submitted.status_code, 201, submitted.text)
                        response = submitted.json()
                        self.assertEqual(response["review"]["status"], "pending")
                        invitation.assert_called_once_with("reviewer@example.com", response["id"])
                        reviewer_headers = {"x-test-user": "reviewer"}
                        other_headers = {"x-test-user": "other"}
                        queue = "/api/submission-reviews"
                        detail = f"{queue}/{response['id']}"
                        self.assertEqual((await client.get(queue, headers=other_headers)).json(), [])
                        self.assertEqual((await client.get(detail)).status_code, 404)
                        self.assertEqual(
                            (await client.post(f"{detail}/decision", json={"decision": "approved"})).status_code,
                            404,
                        )
                        listed_review = (await client.get(queue, headers=reviewer_headers)).json()[0]
                        self.assertEqual(listed_review["submission_id"], response["id"])
                        self.assertEqual(listed_review["respondent_phone"], answers["phone"])
                        assigned = await client.get(detail, headers=reviewer_headers)
                        self.assertEqual(assigned.json()["responses"], answers)
                        self.assertEqual((await client.get(form_path, headers=reviewer_headers)).status_code, 403)

                        def render_pdf(request: httpx.Request) -> httpx.Response:
                            self.assertEqual(request.url.path, "/api/pdf")
                            self.assertEqual(json.loads(request.content), {
                                "title": "Request for training",
                                "fields": [
                                    {"label": "Course", "value": "First aid"},
                                    {"label": "Phone number", "value": answers["phone"]},
                                ],
                                "signature_png": assigned.json()["signature_png"],
                            })
                            return httpx.Response(200, content=b"%PDF-1.4\n%%EOF")

                        generator = httpx.AsyncClient(transport=httpx.MockTransport(render_pdf))
                        with patch("app.reviews.httpx.AsyncClient", return_value=generator) as pdf_client:
                            self.assertEqual((await client.get(f"{detail}/pdf", headers=other_headers)).status_code, 404)
                            pdf_client.assert_not_called()
                            pdf = await client.get(f"{detail}/pdf", headers=reviewer_headers)
                        self.assertEqual(pdf.status_code, 200, pdf.text)
                        self.assertEqual(pdf.content, b"%PDF-1.4\n%%EOF")
                        self.assertEqual(pdf.headers["content-type"], "application/pdf")
                        self.assertEqual(pdf.headers["cache-control"], "no-store")
                        self.assertIn(f"submission-{response['id']}.pdf", pdf.headers["content-disposition"])

                        finance_headers = {"x-test-user": "finance"}
                        first = await client.post(f"{detail}/decision", headers=finance_headers, json={"decision": "approved"})
                        self.assertEqual(first.status_code, 200, first.text)
                        self.assertEqual((first.json()["status"], first.json()["af_status"]), ("pending", "approved"))
                        self.assertIsNone(first.json()["approved_at"])

                        decision = await client.post(
                            f"{detail}/decision", headers=reviewer_headers, json={"decision": "rejected"}
                        )
                        self.assertEqual(decision.status_code, 200, decision.text)
                        self.assertEqual(decision.json()["status"], "rejected")
                        self.assertIsNone(decision.json()["approved_at"])
                        rejection.assert_called_once_with("owner@example.com")
                        repeated = await client.post(
                            f"{detail}/decision", headers=reviewer_headers, json={"decision": "approved"}
                        )
                        self.assertEqual(repeated.status_code, 409, repeated.text)
                        tracked = (await client.get(f"{form_path}/submissions")).json()
                        self.assertEqual(tracked[0]["review"]["status"], "rejected")
                        self.assertIsNotNone(tracked[0]["review"]["decided_at"])
                async with sessions() as db:
                    review = await db.get(SubmissionReview, response["id"])
                    self.assertEqual(review.decided_by_id, accounts["reviewer"].id)
            finally:
                await engine.dispose()

        asyncio.run(review_submission())

    def test_migration_backfills_older_responses_once_and_preserves_invalid_raw_values(self):
        async def backfill_responses():
            engine = create_async_engine("sqlite+aiosqlite:///:memory:")
            sessions = async_sessionmaker(engine, expire_on_commit=False)
            try:
                async with engine.begin() as connection:
                    await connection.run_sync(Base.metadata.create_all)
                async with sessions.begin() as db:
                    owner = HRUser(email="hr@example.com")
                    db.add(owner)
                    await db.flush()
                    form = Form(
                        owner_id=owner.id,
                        status="approved",
                        title="Legacy form",
                        form_fields=[
                            {"name": "start_date", "type": "date"},
                            {"name": "hours", "type": "number"},
                        ],
                    )
                    db.add(form)
                    await db.flush()
                    responses = {"start_date": "2026-06-01", "hours": "unknown"}
                    submission = FormSubmission(form_id=form.id, response_data=responses)
                    db.add(submission)

                for _ in range(2):
                    async with sessions.begin() as db:
                        await migrate_form_response_tables(db)

                async with sessions() as db:
                    migrated = await db.get(Form, form.id)
                    table = form_response_table(form.id, FormStorageSchema.model_validate(migrated.storage_schema))
                    rows = await db.execute(select(
                        table.c.submission_id,
                        table.c[form_response_column_name("start_date")],
                        table.c[form_response_column_name("hours")],
                    ))
                    self.assertEqual(rows.all(), [(submission.id, date(2026, 6, 1), None)])
                    self.assertEqual((await db.get(FormSubmission, submission.id)).response_data, responses)
            finally:
                await engine.dispose()

        asyncio.run(backfill_responses())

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
                    await connection.exec_driver_sql("INSERT INTO forms (id) VALUES ('old-form')")
                    await connection.exec_driver_sql("CREATE TABLE hr_users (id TEXT PRIMARY KEY)")
                    await connection.exec_driver_sql(
                        "CREATE TABLE form_generation_jobs (id TEXT PRIMARY KEY)"
                    )
                    await connection.exec_driver_sql(
                        "CREATE TABLE form_submissions (id TEXT PRIMARY KEY)"
                    )
                    await connection.exec_driver_sql(
                        "CREATE TABLE submission_reviews (submission_id TEXT PRIMARY KEY, status TEXT, decided_at DATETIME)"
                    )
                    await connection.exec_driver_sql("""
                        INSERT INTO submission_reviews VALUES
                            ('old-approved', 'approved', '2026-06-01'), ('old-pending', 'pending', NULL)
                    """)
                    await connection.run_sync(migrate_sqlite_schema)
                    await connection.run_sync(migrate_sqlite_schema)
                    reviews = await connection.exec_driver_sql("""
                        SELECT status, hr_status, af_status, hr_decided_at FROM submission_reviews ORDER BY submission_id
                    """)
                    self.assertEqual(reviews.all(), [
                        ("approved", "approved", None, "2026-06-01"),
                        ("pending", "pending", "pending", None),
                    ])
                    version = await connection.exec_driver_sql(
                        "SELECT version, draft_revision, previous_version_id FROM forms WHERE id = 'old-form'"
                    )
                    self.assertEqual(version.one(), (1, 0, None))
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
        self.assertIn("progress_steps", job_columns)
        self.assertIn("invitation_id", submission_columns)
        self.assertIn("respondent_phone", submission_columns)
        self.assertIn("signature_image", submission_columns)
        self.assertIn("respondent_email", submission_columns)


if __name__ == "__main__":
    unittest.main()
