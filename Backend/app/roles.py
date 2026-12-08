import json
import os
from functools import lru_cache
from pathlib import Path

from app.models import HRUser

ROLE_SETTINGS = {
    "template_admin": "TEMPLATE_ADMIN_EMAILS",
    "validator": "FORM_VALIDATOR_EMAILS",
    "hr_manager": "HR_MANAGER_EMAILS",
}
DEMO_GRANTS_FILE = Path("/data/demo-roles.json")


def demo_enabled() -> bool:
    key = os.getenv("CLERK_SECRET_KEY", "").strip()
    return os.getenv("CLERK_ENVIRONMENT") == "development" and key.startswith("sk_test_") and len(key) > 8


@lru_cache(maxsize=1)
def _read_demo_grants(path: Path, modified_ns: int) -> dict[str, str]:
    return json.loads(path.read_text())


def configured_for(email: str, role: str) -> bool:
    if email.lower() in {
        address.strip().lower()
        for address in os.getenv(ROLE_SETTINGS[role], "").split(",")
    } - {""}:
        return True
    if demo_enabled():
        try:
            grants = _read_demo_grants(DEMO_GRANTS_FILE, DEMO_GRANTS_FILE.stat().st_mtime_ns)
        except FileNotFoundError:
            return False
        return grants.get(role) == email.lower()
    return False


def roles_for(user: HRUser) -> list[str]:
    return ["requester", *(role for role in ROLE_SETTINGS if configured_for(user.email, role))]
