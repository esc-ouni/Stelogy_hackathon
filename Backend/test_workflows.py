from io import BytesIO
import os
import unittest
from unittest.mock import patch

from pypdf import PdfWriter
import httpx
from fastapi import FastAPI, Request
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.database import Base, get_db
from app.models import Form, HRUser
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
        self.notifications = notification.start()
        self.signatures = signatures.start()
        self.addCleanup(notification.stop)
        self.addCleanup(signatures.stop)
        app = FastAPI()
        app.include_router(router)
        app.dependency_overrides[get_db] = override_db
        app.dependency_overrides[get_current_user] = override_user
        self.client = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")
        self.addAsyncCleanup(self.client.aclose)

    async def request(self, method, path, user=REQUESTER, **kwargs):
        return await self.client.request(method, f"/api{path}", headers={"x-test-user": user}, **kwargs)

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

    async def signer(self, method, token, **kwargs):
        return await self.client.request(method, "/api/public/signature", headers={"Authorization": f"Bearer {token}"}, **kwargs)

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
        viewed = await self.signer("GET", first_token)
        self.assertEqual(viewed.status_code, 200, viewed.text)
        self.assertEqual(viewed.json()["responses"], {"replacement": False})
        self.assertEqual(viewed.headers["cache-control"], "no-store")
        self.assertEqual(self.signatures.call_count, 1)
        first = await self.signer("POST", first_token, json={"action": "sign"})
        self.assertEqual(first.status_code, 200, first.text)
        self.assertEqual((await self.signer("POST", first_token, json={"action": "sign"})).status_code, 404)
        self.assertEqual(self.signatures.call_count, 2)
        email, second_token = self.signatures.call_args.args
        self.assertEqual(email, MANAGER)
        self.assertEqual((await self.signer("POST", second_token, json={"action": "sign"})).json()["state"], "completed")
        pdf = await self.request("GET", f"{path}/pdf")
        self.assertEqual(pdf.status_code, 200, pdf.text[:150])
        self.assertTrue(pdf.content.startswith(b"%PDF-"))
        self.assertEqual((await self.request("GET", f"{path}/pdf", OTHER)).status_code, 404)

    async def test_validator_refusal_blocks_signatures(self):
        await self.publish_template()
        path = await self.start_dossier()
        await self.request("POST", f"{path}/submit", json={"responses": {"replacement": False}})
        refused = await self.request("POST", f"{path}/validate", VALIDATOR, json={"action": "refuse"})
        self.assertEqual(refused.json()["state"], "validation_refused")
        self.assertEqual((await self.request("POST", f"{path}/validate", VALIDATOR, json={"action": "approve"})).status_code, 409)
        self.signatures.assert_not_called()
        self.assertEqual(self.notifications.call_count, 2)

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
        self.assertEqual((await self.request("POST", "/dossiers", json={"form_id": FORM_ID})).status_code, 201)
        next_version = await self.request("POST", f"/templates/{draft['id']}/publish", MANAGER, json={"confirmed": True, "reviewed": draft["reviewed"]})
        self.assertEqual(next_version.status_code, 200, next_version.text)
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
        decision = await self.signer("POST", token, json={"action": "refuse"})
        self.assertEqual(decision.json()["state"], "signature_refused")
        self.assertEqual((await self.signer("GET", token)).status_code, 404)
        self.signatures.assert_called_once()
        self.assertEqual((await self.request("GET", f"{path}/pdf")).status_code, 409)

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
