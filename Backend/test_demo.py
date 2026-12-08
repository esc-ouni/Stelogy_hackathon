import io
import json
import os
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import httpx
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.database import Base
from app.demo import ACCOUNT_LABELS, provision_demo_accounts
from app.models import Dossier, Form, HRUser
from app.roles import configured_for, roles_for


class DemoAccountTests(unittest.IsolatedAsyncioTestCase):
    async def test_command_is_repeatable_and_roles_are_available_to_the_api(self):
        users = {}

        def clerk(request):
            if request.method == "GET":
                user = users.get(request.url.params["external_id"])
                return httpx.Response(200, json=[user] if user else [])
            payload = json.loads(request.content)
            self.assertNotIn(payload["external_id"], users)
            user = {
                "id": f"user_{len(users)}", "external_id": payload["external_id"],
                "primary_email_address_id": "primary",
                "email_addresses": [{"id": "primary", "email_address": payload["email_address"][0],
                                     "verification": {"status": "verified"}}],
            }
            users[payload["external_id"]] = user
            return httpx.Response(200, json=user)

        engine = create_async_engine("sqlite+aiosqlite:///:memory:")
        self.addAsyncCleanup(engine.dispose)
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        sessions = async_sessionmaker(engine, expire_on_commit=False)
        transport = httpx.MockTransport(clerk)
        client = httpx.AsyncClient
        with TemporaryDirectory() as directory:
            manifest = Path(directory) / "accounts.json"
            grants = Path(directory) / "roles.json"
            with (
                patch.dict(os.environ, {"CLERK_ENVIRONMENT": "development", "CLERK_SECRET_KEY": "sk_test_dummy"}),
                patch("app.demo.DEMO_ACCOUNTS_FILE", manifest), patch("app.demo.DEMO_GRANTS_FILE", grants),
                patch("app.roles.DEMO_GRANTS_FILE", grants), patch("app.demo.SessionLocal", sessions),
                patch("app.demo.httpx.AsyncClient", side_effect=lambda **kw: client(**kw, transport=transport)),
            ):
                outputs = []
                for _ in range(2):
                    with redirect_stdout(io.StringIO()) as out:
                        await provision_demo_accounts()
                    outputs.append(out.getvalue())
                self.assertEqual(len(users), 4)
                self.assertEqual(outputs[0], outputs[1])
                self.assertEqual(manifest.stat().st_mode & 0o777, 0o600)
                accounts = json.loads(manifest.read_text())["accounts"]
                self.assertNotIn("password", accounts["signer"])
                async with sessions() as db:
                    rows = list(await db.scalars(select(HRUser)))
                    self.assertEqual(len(rows), 4)
                    for role in ACCOUNT_LABELS:
                        user = next(user for user in rows if user.email == accounts[role]["email"])
                        self.assertEqual(roles_for(user), ["requester"] if role == "requester" else ["requester", role])
                    for model in (Dossier, Form):
                        self.assertEqual(await db.scalar(select(func.count()).select_from(model)), 0)
                with patch.dict(os.environ, {"CLERK_ENVIRONMENT": "production"}):
                    self.assertFalse(configured_for(accounts["validator"]["email"], "validator"))
                    with self.assertRaises(RuntimeError):
                        await provision_demo_accounts()
