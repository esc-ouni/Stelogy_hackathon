import asyncio
import hmac
import os
import secrets
from datetime import UTC, datetime, timedelta

from fastapi import HTTPException, Request, Response
from fastapi.security import HTTPAuthorizationCredentials
from pydantic import BaseModel, Field
from sqlalchemy import and_, delete, update
from sqlalchemy.dialects.sqlite import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.invitations import (
    INVITATION_TOKEN_LENGTH,
    EmailConfigurationError,
    EmailDeliveryError,
    hash_invitation_token,
    new_invitation_token,
    send_access_code,
)
from app.models import EmailVerification

CODE_LIFETIME = timedelta(minutes=10)
CODE_COOLDOWN = timedelta(minutes=1)
MAX_CODE_ATTEMPTS = 5
MAX_CODES_PER_LINK = 6
LINK_LIFETIME = timedelta(days=7)
SESSION_LIFETIME = timedelta(hours=1)
SESSION_COOKIE = "rhflow_link_access"
PRIVATE_HEADERS = {"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"}


class VerifyEmailCode(BaseModel):
    code: str = Field(pattern=r"^[0-9]{6}$")


def link_token(credentials: HTTPAuthorizationCredentials | None) -> str:
    if credentials is None or len(credentials.credentials) != INVITATION_TOKEN_LENGTH:
        raise HTTPException(404, "This invitation link is unavailable.", headers=PRIVATE_HEADERS)
    return credentials.credentials


def code_digest(token: str, code: str) -> str:
    return hmac.digest(token.encode(), f"rhflow/email-code/{code}".encode(), "sha256").hex()


async def request_email_code(db: AsyncSession, token: str, recipient: str) -> dict[str, int]:
    now = datetime.now(UTC)
    code = f"{secrets.randbelow(1_000_000):06d}"
    link_hash = hash_invitation_token(token)
    digest = code_digest(token, code)
    values = {"code_digest": digest, "code_expires_at": now + CODE_LIFETIME, "sent_at": now, "attempts": 0}
    verification = EmailVerification
    statement = insert(verification).values(link_hash=link_hash, codes_sent=1, **values)
    claim = await db.execute(statement.on_conflict_do_update(
        index_elements=[verification.link_hash],
        set_={**values, "codes_sent": verification.codes_sent + 1},
        where=and_(verification.sent_at <= now - CODE_COOLDOWN, verification.codes_sent < MAX_CODES_PER_LINK),
    ))
    if claim.rowcount != 1:
        current = await db.get(verification, link_hash)
        if current and current.codes_sent >= MAX_CODES_PER_LINK:
            raise HTTPException(429, "Ask the sender for a new invitation link.", headers=PRIVATE_HEADERS)
        raise HTTPException(429, "Wait one minute before asking for another code.", headers=PRIVATE_HEADERS)
    await db.execute(delete(verification).where(verification.sent_at < now - LINK_LIFETIME))
    await db.commit()
    try:
        await asyncio.to_thread(send_access_code, recipient, code)
    except (EmailConfigurationError, EmailDeliveryError) as exc:
        await db.execute(update(verification).where(
            verification.link_hash == link_hash, verification.code_digest == digest,
        ).values(code_digest=None, codes_sent=verification.codes_sent - 1))
        await db.commit()
        raise HTTPException(503, "The email code could not be sent. Try again in a minute.", headers=PRIVATE_HEADERS) from exc
    return {"retry_after": int(CODE_COOLDOWN.total_seconds())}


async def verify_email_code(
    db: AsyncSession, token: str, code: str, response: Response, *, cookie_path: str
) -> None:
    now = datetime.now(UTC)
    link_hash = hash_invitation_token(token)
    current = await db.get(EmailVerification, link_hash)
    if current is None or current.code_digest is None or current.code_expires_at.replace(tzinfo=UTC) <= now:
        raise HTTPException(400, "Request a new email code.", headers=PRIVATE_HEADERS)
    if current.attempts >= MAX_CODE_ATTEMPTS:
        raise HTTPException(429, "Too many incorrect attempts. Request a new email code.", headers=PRIVATE_HEADERS)
    update_code = update(EmailVerification).where(
        EmailVerification.link_hash == link_hash,
        EmailVerification.code_digest == current.code_digest,
        EmailVerification.code_expires_at > now,
        EmailVerification.attempts < MAX_CODE_ATTEMPTS,
    ).execution_options(synchronize_session=False)
    if not hmac.compare_digest(code_digest(token, code), current.code_digest):
        result = await db.execute(update_code.values(attempts=EmailVerification.attempts + 1))
        await db.commit()
        if result.rowcount != 1:
            raise HTTPException(400, "Request a new email code.", headers=PRIVATE_HEADERS)
        raise HTTPException(400, "That verification code is incorrect.", headers=PRIVATE_HEADERS)

    session = new_invitation_token()
    result = await db.execute(update_code.values(
        code_digest=None, session_hash=hash_invitation_token(session), session_expires_at=now + SESSION_LIFETIME,
    ))
    if result.rowcount != 1:
        raise HTTPException(400, "This email code has already been used or expired.", headers=PRIVATE_HEADERS)
    await db.commit()
    secure = os.getenv("CLERK_ENVIRONMENT") == "production" or os.getenv("PUBLIC_APP_URL", "").startswith("https://")
    response.set_cookie(SESSION_COOKIE, session, path=cookie_path, httponly=True, secure=secure,
                        samesite="strict", max_age=int(SESSION_LIFETIME.total_seconds()))


async def require_email_access(db: AsyncSession, request: Request, token: str) -> None:
    session = request.cookies.get(SESSION_COOKIE, "")
    if len(session) == INVITATION_TOKEN_LENGTH:
        verification = await db.get(EmailVerification, hash_invitation_token(token))
        if (verification is not None and verification.session_hash and verification.session_expires_at
                and verification.session_expires_at.replace(tzinfo=UTC) > datetime.now(UTC)
                and hmac.compare_digest(verification.session_hash, hash_invitation_token(session))):
            return
    raise HTTPException(401, "Verify your email address to open this invitation.", headers=PRIVATE_HEADERS)
