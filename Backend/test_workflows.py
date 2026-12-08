from io import BytesIO
from datetime import UTC, datetime, timedelta
import os
import unittest
from unittest.mock import patch

from pypdf import PdfReader, PdfWriter
import httpx
from fastapi import FastAPI, Request
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.database import Base, get_db
from app.invitations import EmailDeliveryError, send_request_invitation
from app.localization import enable_localization
from app.models import DossierEvent, EmailVerification, Form, HRUser, RequestInvitation, SignatureStep
from app.request_links import router as request_links_router
from app.security import get_current_user
from app.workflows import router

ADMIN = "admin@example.com"
REQUESTER = "requester@example.com"
VALIDATOR = "validator@example.com"
MANAGER = "manager@example.com"
OTHER = "other@example.com"
FORM_ID = "4cb1c33a-7aa0-4b6e-b71b-0ed0b50ff835"


def sample_pdf():
    output = BytesIO()
    writer = PdfWriter()
    writer.add_blank_page(width=100, height=100)
    writer.write(output)
    return output.getvalue()


class WorkflowTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.engine = create_async_engine("sqlite+aiosqlite:///:memory:")
        self.addAsyncCleanup(self.engine.dispose)
        sessions = async_sessionmaker(self.engine, expire_on_commit=False)
        self.sessions = sessions
        async with self.engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
        async with sessions() as db:
            db.add_all([HRUser(id=email, email=email) for email in (ADMIN, REQUESTER, VALIDATOR, MANAGER, OTHER)])
            db.add(Form(id=FORM_ID, owner_id=ADMIN, title="Recruitment", form_fields=[]))
            await db.commit()

        async def override_db():
            async with sessions() as db:
                yield db

        async def override_user(request: Request):
            email = request.headers["x-test-user"]
            return HRUser(id=email, email=email)

        env = patch.dict(os.environ, {
            "TEMPLATE_ADMIN_EMAILS": ADMIN,
            "FORM_VALIDATOR_EMAILS": VALIDATOR,
            "HR_MANAGER_EMAILS": MANAGER,
        })
        env.start()
        self.addCleanup(env.stop)
        notification = patch("app.workflows.send_dossier_notification")
        signatures = patch("app.workflows.send_signature_invitation")
        invitations = patch("app.request_links.send_request_invitation")
        codes = patch("app.email_access.send_access_code")
        self.notifications = notification.start()
        self.signatures = signatures.start()
        self.invitations = invitations.start()
        self.codes = codes.start()
        self.addCleanup(notification.stop)
        self.addCleanup(signatures.stop)
        self.addCleanup(invitations.stop)
        self.addCleanup(codes.stop)
        app = FastAPI()
        enable_localization(app)
        app.include_router(router)
        app.include_router(request_links_router)
        app.dependency_overrides[get_db] = override_db
        app.dependency_overrides[get_current_user] = override_user
        self.client = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")
        self.addAsyncCleanup(self.client.aclose)

    async def request(self, method, path, user=REQUESTER, *, language="en", **kwargs):
        return await self.client.request(method, f"/api{path}", headers={"x-test-user": user, "Accept-Language": language}, **kwargs)

    def template(self):
        return {
            "title": "Recruitment",
            "fields": [
                {"name": "replacement", "label": "Replacement?", "type": "checkbox", "required": True, "requirement_confirmed": True},
                {"name": "person", "label": "Person to replace", "type": "text", "required": True, "requirement_confirmed": True,
                 "visible_when": {"field": "replacement", "equals": True}},
            ],
            "validator_email": VALIDATOR,
            "signers": [
                {"name": "Requester", "role": "Requester", "email": REQUESTER},
                {"name": "HR Manager", "role": "HR", "email": MANAGER},
            ],
            "managers": [MANAGER],
            "allow_attachments": True,
        }

    async def publish_template(self):
        saved = await self.request("PUT", f"/templates/{FORM_ID}", ADMIN, json=self.template())
        self.assertEqual(saved.status_code, 200, saved.text)
        published = await self.request("POST", f"/templates/{FORM_ID}/publish", ADMIN, json={"confirmed": True, "reviewed": saved.json()["reviewed"]})
        self.assertEqual(published.status_code, 200, published.text)

    async def start_dossier(self):
        response = await self.request("POST", "/dossiers", json={"form_id": FORM_ID})
        self.assertEqual(response.status_code, 201, response.text)
        return f"/dossiers/{response.json()['id']}"

    async def invitation(self, method, kind, token, suffix="", *, language="en", **kwargs):
        return await self.client.request(method, f"/api/public/{kind}{suffix}", headers={
            "Authorization": f"Bearer {token}", "Accept-Language": language,
        }, **kwargs)

    async def signer(self, method, token, **kwargs):
        return await self.invitation(method, "signature", token, **kwargs)

    async def verify_recipient(self, kind, token, expected_email):
        sent = await self.invitation("POST", kind, token, "/code")
        self.assertEqual(sent.status_code, 202, sent.text)
        recipient, code = self.codes.call_args.args
        self.assertEqual(recipient, expected_email)
        self.assertRegex(code, r"^[0-9]{6}$")
        verified = await self.invitation("POST", kind, token, "/verify", json={"code": code})
        self.assertEqual(verified.status_code, 204, verified.text)
        self.assertIn("HttpOnly", verified.headers["set-cookie"])

    async def test_roles_validation_and_sequential_signing(self):
        self.assertEqual((await self.request("PUT", f"/templates/{FORM_ID}", json=self.template())).status_code, 404)
        await self.publish_template()
        path = await self.start_dossier()
        self.assertEqual((await self.request("GET", path, VALIDATOR)).status_code, 404)
        self.assertEqual((await self.request("GET", path, MANAGER)).status_code, 404)
        self.assertEqual((await self.request("GET", path, OTHER)).status_code, 404)
        invalid = await self.request("POST", f"{path}/submit", json={"responses": {"replacement": True}})
        self.assertEqual(invalid.status_code, 422, invalid.text)
        file_response = await self.request("POST", f"{path}/attachments", files={"file": ("sample.pdf", sample_pdf(), "application/pdf")})
        self.assertEqual(file_response.status_code, 201, file_response.text)
        attachment_path = f"{path}/attachments/{file_response.json()['id']}"
        self.assertEqual((await self.request("GET", attachment_path, OTHER)).status_code, 404)

        submitted = await self.request("POST", f"{path}/submit", json={"responses": {"replacement": False}})
        self.assertEqual(submitted.status_code, 200, submitted.text)
        self.notifications.assert_called_once()
        self.signatures.assert_not_called()
        self.assertEqual((await self.request("GET", attachment_path, VALIDATOR)).status_code, 200)
        self.assertEqual((await self.request("GET", path, MANAGER)).status_code, 200)
        self.assertEqual((await self.request("POST", f"{path}/validate", MANAGER, json={"action": "approve"})).status_code, 403)
        self.assertEqual((await self.request("PUT", path, json={"responses": {}})).status_code, 403)

        validated = await self.request("POST", f"{path}/validate", VALIDATOR, json={"action": "approve"})
        self.assertEqual(validated.status_code, 200, validated.text)
        self.assertEqual(self.signatures.call_count, 1)
        email, first_token = self.signatures.call_args.args
        self.assertEqual(email, REQUESTER)
        self.assertEqual((await self.signer("GET", first_token)).status_code, 401)
        self.assertEqual((await self.signer("POST", first_token, json={"action": "sign"})).status_code, 401)
        self.assertEqual((await self.invitation("GET", "signature", first_token, f"/attachments/{file_response.json()['id']}")).status_code, 401)
        self.codes.assert_not_called()
        await self.verify_recipient("signature", first_token, REQUESTER)
        viewed = await self.signer("GET", first_token)
        self.assertEqual(viewed.status_code, 200, viewed.text)
        self.assertEqual(viewed.json()["email"], REQUESTER)
        self.assertEqual(viewed.json()["responses"], {"replacement": False})
        self.assertEqual(viewed.headers["cache-control"], "no-store")
        self.assertEqual(self.signatures.call_count, 1)
        first = await self.signer("POST", first_token, json={"action": "sign"})
        self.assertEqual(first.status_code, 200, first.text)
        self.assertEqual((await self.signer("POST", first_token, json={"action": "sign"})).status_code, 404)
        self.assertEqual(self.signatures.call_count, 2)
        self.assertEqual((await self.request("GET", f"{path}/pdf")).status_code, 409)
        email, second_token = self.signatures.call_args.args
        self.assertEqual(email, MANAGER)
        self.assertEqual((await self.signer("GET", second_token)).status_code, 401)
        await self.verify_recipient("signature", second_token, MANAGER)
        self.assertEqual((await self.signer("POST", second_token, json={"action": "sign"})).json()["state"], "completed")
        pdf = await self.request("GET", f"{path}/pdf")
        self.assertEqual(pdf.status_code, 200, pdf.text[:150])
        self.assertEqual(pdf.headers["content-type"], "application/pdf")
        self.assertEqual(pdf.headers["cache-control"], "no-store")
        self.assertTrue(pdf.content.startswith(b"%PDF-"))
        text = "".join(page.extract_text() for page in PdfReader(BytesIO(pdf.content)).pages)
        for expected in ("Replacement?", "Validation", VALIDATOR, REQUESTER, MANAGER, "sample.pdf", "Signed on", "Page 1"):
            self.assertIn(expected, text)
        french = await self.request("GET", f"{path}/pdf", VALIDATOR, language="fr")
        self.assertEqual(french.status_code, 200, french.text[:150])
        self.assertEqual(french.headers["content-language"], "fr")
        text = "".join(page.extract_text() for page in PdfReader(BytesIO(french.content)).pages)
        for expected in ("Réponses validées", "Replacement?", "Non", "Signé le", "Empreinte SHA-256"):
            self.assertIn(expected, text)
        self.assertEqual(text.count("Signé le"), 2)
        self.assertLess(text.index(REQUESTER), text.index(MANAGER))
        self.assertEqual((await self.request("GET", f"{path}/pdf", OTHER)).status_code, 404)

    async def test_publish_requires_choice_confirmation_and_valid_conditions_and_presets(self):
        edited = self.template()
        edited["fields"][0]["default_value"] = True
        edited["fields"].extend([
            {"name": "annual_salary", "label": "Annual salary", "type": "amount", "required": True, "requirement_confirmed": True,
             "visible_when": {"field": "replacement", "equals": "yes"}},
            {"name": "contract", "label": "Contract", "type": "select", "options": ["CDI", "CDD"], "default_value": "Unknown",
             "required": True, "requirement_confirmed": True},
        ])
        edited["validator_name"] = "Review Owner"
        edited["validator_role"] = "Recruitment reviewer"
        async def try_publish():
            saved = await self.request("PUT", f"/templates/{FORM_ID}", ADMIN, json=edited)
            self.assertEqual(saved.status_code, 200, saved.text)
            return await self.request("POST", f"/templates/{FORM_ID}/publish", ADMIN,
                                      json={"confirmed": True, "reviewed": saved.json()["reviewed"]})

        rejected = await try_publish()
        self.assertIn("condition value", rejected.text)
        edited["fields"][2]["visible_when"]["equals"] = True
        rejected = await try_publish()
        self.assertIn("one choice or several", rejected.text)
        edited["fields"][3]["choice_mode_confirmed"] = True
        rejected = await try_publish()
        self.assertIn("valid preset", rejected.text)
        edited["fields"][3]["default_value"] = "CDI"
        published = await try_publish()
        self.assertEqual(published.status_code, 200, published.text)

        path = await self.start_dossier()
        invalid = await self.request("POST", f"{path}/submit", json={"responses": {"person": "Sample Employee"}})
        self.assertEqual(invalid.status_code, 422, invalid.text)
        self.assertIn("Annual salary", invalid.text)
        submitted = await self.request("POST", f"{path}/submit", json={"responses": {"person": "Sample Employee", "annual_salary": "50000"}})
        self.assertEqual(submitted.status_code, 200, submitted.text)
        await self.request("POST", f"{path}/validate", VALIDATOR, json={"action": "approve"})
        snapshot = (await self.request("GET", path)).json()["snapshot"]
        self.assertEqual(snapshot["responses"]["contract"], "CDI")
        self.assertIs(snapshot["responses"]["replacement"], True)
        self.assertEqual(snapshot["validator_name"], "Review Owner")
        self.assertIsNotNone(snapshot["validated_at"])

    async def test_email_failure_expiry_resend_and_cancel_keep_the_same_active_step(self):
        await self.publish_template()
        path = await self.start_dossier()
        self.notifications.side_effect = EmailDeliveryError("Test delivery failure")
        await self.request("POST", f"{path}/submit", json={"responses": {"replacement": False}})
        self.assertEqual((await self.request("GET", path)).json()["notification"]["status"], "failed")
        self.notifications.side_effect = None
        self.signatures.side_effect = EmailDeliveryError("Test delivery failure")
        await self.request("POST", f"{path}/validate", VALIDATOR, json={"action": "approve"})
        first_token = self.signatures.call_args.args[1]
        self.assertEqual((await self.request("GET", path)).json()["notification"]["status"], "failed")
        dossier_id = path.rsplit("/", 1)[-1]
        async with self.sessions() as db:
            step = await db.get(SignatureStep, (dossier_id, 0))
            step.expires_at = datetime.now(UTC) - timedelta(minutes=2)
            for record in await db.scalars(select(DossierEvent).where(DossierEvent.dossier_id == dossier_id)):
                record.created_at = step.expires_at
            await db.commit()
        expired = await self.signer("POST", first_token, json={"action": "sign"})
        self.assertEqual(expired.status_code, 404)
        self.assertIn("expired", expired.text)
        self.assertEqual((await self.request("GET", path)).json()["notification"]["status"], "expired")
        self.signatures.side_effect = None
        resent = await self.request("POST", f"{path}/resend", MANAGER)
        self.assertEqual(resent.status_code, 200, resent.text)
        self.assertEqual(self.signatures.call_count, 2)
        address, fresh_token = self.signatures.call_args.args
        self.assertEqual(address, REQUESTER)
        self.assertNotEqual(first_token, fresh_token)
        record = (await self.request("GET", path)).json()
        self.assertEqual(record["active_step"], 0)
        self.assertEqual(record["notification"]["status"], "sent")
        self.assertEqual((await self.request("POST", f"{path}/cancel", MANAGER)).json()["state"], "cancelled")
        self.assertEqual((await self.signer("POST", fresh_token, json={"action": "sign"})).status_code, 404)

    async def test_changed_signature_evidence_blocks_export_and_reads(self):
        await self.publish_template()
        path = await self.start_dossier()
        await self.request("POST", f"{path}/submit", json={"responses": {"replacement": False}})
        await self.request("POST", f"{path}/validate", VALIDATOR, json={"action": "approve"})
        for _ in range(2):
            email = self.signatures.call_args.args[0]
            token = self.signatures.call_args.args[1]
            await self.verify_recipient("signature", token, email)
            self.assertEqual((await self.signer("POST", token, json={"action": "sign"})).status_code, 200)
        async with self.sessions() as db:
            step = await db.get(SignatureStep, (path.rsplit("/", 1)[-1], 0))
            step.decided_at += timedelta(minutes=1)
            await db.commit()
        self.assertEqual((await self.request("GET", path)).status_code, 409)
        self.assertEqual((await self.request("GET", f"{path}/pdf")).status_code, 409)

    async def test_validator_refusal_blocks_signatures(self):
        await self.publish_template()
        path = await self.start_dossier()
        await self.request("POST", f"{path}/submit", json={"responses": {"replacement": False}})
        refused = await self.request("POST", f"{path}/validate", VALIDATOR, json={"action": "refuse"})
        self.assertEqual(refused.json()["state"], "validation_refused")
        self.assertEqual((await self.request("POST", f"{path}/validate", VALIDATOR, json={"action": "approve"})).status_code, 409)
        self.signatures.assert_not_called()
        self.assertEqual(self.notifications.call_count, 2)

    async def test_lists_filter_by_role_and_dossier_state(self):
        await self.publish_template()
        draft = await self.start_dossier()
        submitted = await self.start_dossier()
        await self.request("POST", f"{submitted}/submit", json={"responses": {"replacement": False}})
        for user, expected in (
            (REQUESTER, {draft.split("/")[-1]: False, submitted.split("/")[-1]: False}),
            (VALIDATOR, {submitted.split("/")[-1]: True}),
            (MANAGER, {submitted.split("/")[-1]: False}),
            (OTHER, {}),
        ):
            result = await self.request("GET", "/dossiers", user)
            self.assertEqual(result.status_code, 200, result.text)
            self.assertEqual({row["id"]: row["assigned_review"] for row in result.json()}, expected)
        latest = await self.request("GET", "/dossiers?limit=1")
        self.assertEqual([row["id"] for row in latest.json()], [submitted.rsplit("/", 1)[-1]])
        older_path = f"/dossiers?limit=1&before={latest.json()[0]['id']}"
        older = await self.request("GET", older_path)
        self.assertEqual([row["id"] for row in older.json()], [draft.rsplit("/", 1)[-1]])
        self.assertEqual((await self.request("GET", older_path, VALIDATOR)).json(), [])
        with patch.dict(os.environ, {"HR_MANAGER_EMAILS": f"{MANAGER},{OTHER}"}):
            self.assertEqual((await self.request("GET", "/dossiers", OTHER)).json(), [])
            entries = (await self.request("GET", "/templates?limit=1", OTHER)).json()
            self.assertEqual([(row["can_request"], row["can_edit"]) for row in entries], [(True, False)])
            self.assertEqual((await self.request("GET", f"/templates?before={entries[0]['id']}", OTHER)).json(), [])

    async def test_manager_revision_keeps_previous_dossier_version(self):
        await self.publish_template()
        path = await self.start_dossier()
        edited = self.template()
        edited["title"] = "Updated recruitment"
        edited["signers"][0]["email"] = OTHER
        edited["fields"][0]["label"] = "Is this a replacement?"
        revision = await self.request("PUT", f"/templates/{FORM_ID}", MANAGER, json=edited)
        self.assertEqual(revision.status_code, 200, revision.text)
        draft = revision.json()
        self.assertEqual(draft["version"], 2)
        available = (await self.request("GET", "/templates")).json()
        self.assertEqual([row["id"] for row in available], [FORM_ID])
        self.assertEqual((await self.request("POST", "/dossiers", json={"form_id": FORM_ID})).status_code, 201)
        next_version = await self.request("POST", f"/templates/{draft['id']}/publish", MANAGER, json={"confirmed": True, "reviewed": draft["reviewed"]})
        self.assertEqual(next_version.status_code, 200, next_version.text)
        available = (await self.request("GET", "/templates")).json()
        self.assertEqual([row["id"] for row in available], [draft["id"]])
        self.assertEqual((await self.request("POST", "/dossiers", json={"form_id": FORM_ID})).status_code, 404)
        new_dossier = await self.request("POST", "/dossiers", json={"form_id": draft["id"]})
        self.assertEqual(new_dossier.status_code, 201, new_dossier.text)
        old = await self.request("GET", path)
        self.assertEqual(old.json()["version"], 1)
        self.assertEqual(old.json()["fields"][0]["label"], "Replacement?")
        await self.request("POST", f"{path}/submit", json={"responses": {"replacement": False}})
        await self.request("POST", f"{path}/validate", VALIDATOR, json={"action": "approve"})
        self.assertEqual(self.signatures.call_args.args[0], REQUESTER)

    async def test_signer_refusal_ends_the_circuit(self):
        await self.publish_template()
        path = await self.start_dossier()
        await self.request("POST", f"{path}/submit", json={"responses": {"replacement": False}})
        await self.request("POST", f"{path}/validate", VALIDATOR, json={"action": "approve"})
        token = self.signatures.call_args.args[1]
        await self.verify_recipient("signature", token, REQUESTER)
        decision = await self.signer("POST", token, json={"action": "refuse"})
        self.assertEqual(decision.json()["state"], "signature_refused")
        self.assertEqual((await self.signer("GET", token)).status_code, 404)
        self.signatures.assert_called_once()
        self.assertEqual((await self.request("GET", f"{path}/pdf")).status_code, 409)

    async def test_invited_recipient_can_fill_only_after_otp_and_submit(self):
        await self.publish_template()
        invite = f"/templates/{FORM_ID}/invite"
        guest = "new-recipient@example.com"
        self.assertEqual((await self.request("POST", invite, OTHER, json={"email": guest})).status_code, 404)
        sent = await self.request("POST", invite, ADMIN, json={"email": guest})
        self.assertEqual(sent.status_code, 201, sent.text)
        self.assertTrue(sent.json()["sent"])
        recipient, token = self.invitations.call_args.args
        self.assertEqual(recipient, guest)
        draft = {"responses": {"replacement": True, "person": "Sample Employee"}}
        self.assertEqual((await self.invitation("GET", "request", token)).status_code, 401)
        self.assertEqual((await self.invitation("PUT", "request", token, json=draft)).status_code, 401)
        self.codes.assert_not_called()

        await self.verify_recipient("request", token, guest)
        form = await self.invitation("GET", "request", token)
        self.assertEqual(form.status_code, 200, form.text)
        self.assertEqual(form.json()["title"], "Recruitment")
        self.assertEqual((await self.invitation("PUT", "request", token, json=draft)).status_code, 200)
        self.assertEqual((await self.invitation("GET", "request", token)).json()["responses"], draft["responses"])
        pdf = await self.invitation("POST", "request", token, "/attachments", files={"file": ("sample.pdf", sample_pdf())})
        self.assertEqual(pdf.status_code, 201, pdf.text)
        self.assertEqual((await self.invitation("GET", "request", token, f"/attachments/{pdf.json()['id']}")).status_code, 200)
        submitted = await self.invitation("POST", "request", token, "/submit", json=draft)
        self.assertEqual(submitted.status_code, 200, submitted.text)
        self.assertEqual(submitted.json()["state"], "awaiting_validation")
        self.assertEqual(self.notifications.call_args.args[0], VALIDATOR)
        self.assertEqual((await self.invitation("GET", "request", token)).status_code, 404)
        self.signatures.assert_not_called()

    async def test_codes_expire_limit_guesses_and_are_consumed_once(self):
        await self.publish_template()
        await self.request("POST", f"/templates/{FORM_ID}/invite", ADMIN, json={"email": REQUESTER})
        token = self.invitations.call_args.args[1]
        sent = await self.invitation("POST", "request", token, "/code")
        self.assertEqual(sent.status_code, 202)
        self.assertEqual((await self.invitation("POST", "request", token, "/code")).status_code, 429)
        code = self.codes.call_args.args[1]
        wrong = f"{(int(code) + 1) % 1_000_000:06d}"
        for _ in range(5):
            invalid = await self.invitation("POST", "request", token, "/verify", json={"code": wrong})
            self.assertEqual(invalid.status_code, 400, invalid.text)
        self.assertEqual((await self.invitation("POST", "request", token, "/verify", json={"code": code})).status_code, 429)
        async with self.sessions() as db:
            row = await db.scalar(select(EmailVerification))
            row.sent_at = row.code_expires_at = datetime.now(UTC) - timedelta(minutes=2)
            await db.commit()
        self.assertEqual((await self.invitation("POST", "request", token, "/verify", json={"code": code})).status_code, 400)
        await self.verify_recipient("request", token, REQUESTER)
        reused = await self.invitation("POST", "request", token, "/verify", json={"code": self.codes.call_args.args[1]})
        self.assertEqual(reused.status_code, 400)

    async def test_french_invitation_and_form_errors_use_the_selected_language(self):
        await self.publish_template()
        path = f"/templates/{FORM_ID}/invite"
        result = await self.request("POST", path, ADMIN, language="fr-FR, en;q=0.5", json={"email": REQUESTER})
        self.assertEqual(result.status_code, 201)
        self.assertEqual(result.headers["content-language"], "fr")
        self.assertEqual(self.invitations.call_args.kwargs["language"], "fr")
        token = self.invitations.call_args.args[1]
        with patch("app.invitations._send_email") as send:
            send_request_invitation(REQUESTER, token, language="fr")
        self.assertEqual(send.call_args.args[1], "Formulaire à remplir dans RH Flow")
        self.assertTrue(f"/fill?lang=fr#{token}" in send.call_args.args[2])

        locked = await self.invitation("GET", "request", token, language="fr")
        self.assertEqual(locked.status_code, 401)
        self.assertEqual(locked.json()["detail"], "Vérifiez votre adresse e-mail pour ouvrir cette invitation.")
        await self.verify_recipient("request", token, REQUESTER)
        invalid = await self.invitation("POST", "request", token, "/submit", language="fr", json={"responses": {}})
        self.assertEqual(invalid.json()["detail"], "Répondez à « Replacement? ».")
        submitted = await self.invitation("POST", "request", token, "/submit", language="fr", json={"responses": {"replacement": False}})
        self.assertEqual(submitted.status_code, 200)
        self.assertEqual(self.notifications.call_args.kwargs["language"], "fr")

    async def test_failed_invitation_can_be_resent_without_creating_a_second_draft(self):
        await self.publish_template()
        path = f"/templates/{FORM_ID}/invite"
        self.invitations.side_effect = EmailDeliveryError("Test delivery failure")
        self.assertFalse((await self.request("POST", path, ADMIN, json={"email": REQUESTER})).json()["sent"])
        old_token = self.invitations.call_args.args[1]
        async with self.sessions() as db:
            invitation = await db.scalar(select(RequestInvitation))
            draft_id = invitation.dossier_id
            invitation.sent_at = datetime.now(UTC) - timedelta(minutes=2)
            await db.commit()
        self.invitations.side_effect = None
        self.assertTrue((await self.request("POST", path, MANAGER, json={"email": REQUESTER})).json()["sent"])
        token = self.invitations.call_args.args[1]
        self.assertNotEqual(token, old_token)
        self.assertEqual((await self.invitation("GET", "request", old_token)).status_code, 404)
        self.assertEqual((await self.request("GET", "/dossiers")).json()[0]["id"], draft_id)
        self.assertEqual(len((await self.request("GET", "/dossiers")).json()), 1)

    async def test_source_matrix_and_required_attachment(self):
        template = self.template()
        template["fields"].extend([
            {"name": "salary", "label": "Compensation", "type": "table", "columns": ["Current", "Requested"],
             "rows": ["Fixed", "Variable"], "required": True, "requirement_confirmed": True},
            {"name": "reference", "label": "Reference", "type": "attachment", "required": True, "requirement_confirmed": True},
        ])
        saved = await self.request("PUT", f"/templates/{FORM_ID}", ADMIN, json=template)
        published = await self.request("POST", f"/templates/{FORM_ID}/publish", ADMIN,
                                       json={"confirmed": True, "reviewed": saved.json()["reviewed"]})
        self.assertEqual(published.status_code, 200, published.text)
        path = await self.start_dossier()
        payload = {"responses": {"replacement": False, "salary": [["100", "120"], ["15", "20"]]}}
        self.assertEqual((await self.request("POST", f"{path}/submit", json=payload)).status_code, 422)
        upload = await self.request("POST", f"{path}/attachments?field_name=reference",
                                    files={"file": ("reference.pdf", sample_pdf(), "application/pdf")})
        self.assertEqual(upload.status_code, 201, upload.text)
        self.assertEqual((await self.request("POST", f"{path}/submit",
                                            json={"responses": {"replacement": False, "salary": [["bad"]]}})).status_code, 422)
        self.assertEqual((await self.request("POST", f"{path}/submit", json=payload)).status_code, 200)

    async def test_publish_requires_the_reviewed_version(self):
        template = self.template()
        first = await self.request("PUT", f"/templates/{FORM_ID}", ADMIN, json=template)
        template["validator_email"] = "different@example.com"
        changed = await self.request("PUT", f"/templates/{FORM_ID}", ADMIN, json=template)
        self.assertEqual(changed.status_code, 200)
        result = await self.request("POST", f"/templates/{FORM_ID}/publish", ADMIN,
                                    json={"confirmed": True, "reviewed": first.json()["reviewed"]})
        self.assertEqual(result.status_code, 409)
