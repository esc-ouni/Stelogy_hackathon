"""Provision and display the local Clerk identities used for manual role testing."""
import asyncio
import fcntl
import json
import os
import secrets
from pathlib import Path
from tempfile import NamedTemporaryFile, TemporaryDirectory
from uuid import NAMESPACE_URL, uuid5

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import SessionLocal, engine
from app.models import HRUser
from app.roles import DEMO_GRANTS_FILE, ROLE_SETTINGS, demo_enabled

DEMO_ACCOUNTS_FILE = Path("/data/demo-accounts.json")
ACCOUNT_LABELS = {
    "template_admin": "Template administrator",
    "requester": "Requester",
    "validator": "Form validator",
    "hr_manager": "HR manager",
}


def read_or_create_accounts(path: Path) -> dict:
    if path.exists():
        return json.loads(path.read_text())
    installation = secrets.token_hex(4)
    accounts = {
        role: {
            "email": f"rhflow-{role.replace('_', '-')}-{installation}+clerk_test@example.com",
            "password": "Aa1!" + secrets.token_urlsafe(24),
        }
        for role in ACCOUNT_LABELS
    }
    accounts["signer"] = {"email": f"rhflow-signer-{installation}@example.com"}
    data = {"installation": installation, "accounts": accounts}
    # Publish a complete file atomically, retaining NamedTemporaryFile's 0600 permissions.
    with NamedTemporaryFile(mode="w", dir=path.parent) as temp:
        json.dump(data, temp, indent=2)
        temp.flush()
        try:
            os.link(temp.name, path)
        except FileExistsError:
            return json.loads(path.read_text())
    return data


async def clerk_demo_user(client: httpx.AsyncClient, external_id: str, account: dict) -> str:
    async def lookup():
        response = await client.get("/v1/users", params={"external_id": external_id})
        response.raise_for_status()
        return next((user for user in response.json() if user.get("external_id") == external_id), None)

    user = await lookup()
    if user is None:
        response = await client.post("/v1/users", json={
            "external_id": external_id,
            "email_address": [account["email"]],
            "password": account["password"],
        })
        if response.status_code in {409, 422}:
            # Another startup may have provisioned the same identity.
            user = await lookup()
        if user is None:
            response.raise_for_status()
            user = response.json()
    primary = next((
        address for address in user.get("email_addresses", [])
        if address.get("id") == user.get("primary_email_address_id")
    ), {})
    if (
        user.get("external_id") != external_id
        or primary.get("email_address") != account["email"]
        or (primary.get("verification") or {}).get("status") != "verified"
    ):
        raise RuntimeError("The demo Clerk user does not have the expected verified email.")
    return user["id"]


async def seed_demo(db: AsyncSession, client: httpx.AsyncClient, manifest: dict) -> None:
    accounts = manifest["accounts"]
    namespace = f"rhflow-demo:{manifest['installation']}"
    clerk_ids = {
        role: await clerk_demo_user(client, f"{namespace}:{role}", accounts[role])
        for role in ACCOUNT_LABELS
    }
    for role, clerk_id in clerk_ids.items():
        account = accounts[role]
        local_id = str(uuid5(NAMESPACE_URL, f"{namespace}:{role}"))
        user = await db.scalar(select(HRUser).where(HRUser.email == account["email"]))
        if user is None:
            user = HRUser(id=local_id, email=account["email"], clerk_user_id=clerk_id)
            db.add(user)
        elif user.id != local_id:
            raise RuntimeError("The demo email is already associated with a different local account.")
        else:
            user.clerk_user_id = clerk_id

    await db.commit()


async def provision_demo_accounts() -> None:
    if not demo_enabled():
        raise RuntimeError("Demo accounts require the local Compose stack and a Clerk Development secret key.")
    manifest = read_or_create_accounts(DEMO_ACCOUNTS_FILE)
    accounts = manifest["accounts"]
    # Separate CLI invocations may share both the Clerk instance and the SQLite volume.
    with DEMO_ACCOUNTS_FILE.open() as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        async with httpx.AsyncClient(
            base_url="https://api.clerk.com",
            headers={"Authorization": f"Bearer {os.environ['CLERK_SECRET_KEY'].strip()}"},
            timeout=15,
        ) as client, SessionLocal() as db:
            await seed_demo(db, client, manifest)

        # The running API only needs the three staff email grants.
        with TemporaryDirectory(dir=DEMO_GRANTS_FILE.parent) as temp_dir:
            grants = Path(temp_dir) / DEMO_GRANTS_FILE.name
            grants.touch(mode=0o600)
            grants.write_text(json.dumps({role: accounts[role]["email"] for role in ROLE_SETTINGS}))
            grants.replace(DEMO_GRANTS_FILE)

    for role, label in ACCOUNT_LABELS.items():
        print(f"{label}: {accounts[role]['email']}  {accounts[role]['password']}")
    print("Clerk email verification code for these test addresses: 424242")
    print(f"Signer (email link in Mailpit): {accounts['signer']['email']}")


async def main():
    try:
        await provision_demo_accounts()
    except httpx.HTTPStatusError as exc:
        # Clerk error responses can include submitted account information.
        raise SystemExit(f"Clerk returned HTTP {exc.response.status_code}. Check the development instance and retry.") from None
    except (httpx.RequestError, RuntimeError) as exc:
        raise SystemExit(str(exc)) from None
    finally:
        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
