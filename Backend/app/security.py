import asyncio
import os
import urllib.error
from typing import Any

import httpx
import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from jwt.exceptions import PyJWKClientConnectionError, PyJWKClientError
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.models import HRUser
from app.schemas import UserRead

bearer_scheme = HTTPBearer(auto_error=False)
CLERK_ISSUER = os.getenv("CLERK_ISSUER", "").strip().rstrip("/")
CLERK_SECRET_KEY = os.getenv("CLERK_SECRET_KEY", "").strip()
ADMIN_EMAILS = {email.strip().lower() for email in os.getenv("ADMIN_EMAILS", "").split(",") if email.strip()}
CLERK_AUTHORIZED_PARTIES = {
    party.strip()
    for party in os.getenv(
        "CLERK_AUTHORIZED_PARTIES",
        "http://localhost:8080,http://localhost:5173",
    ).split(",")
    if party.strip()
}
clerk_jwks_client = (
    jwt.PyJWKClient(
        f"{CLERK_ISSUER}/.well-known/jwks.json",
        cache_jwk_set=True,
        lifespan=300,
        timeout=5,
    )
    if CLERK_ISSUER
    else None
)


async def _decode_clerk_session_token(token: str) -> dict[str, Any]:
    if clerk_jwks_client is None or not CLERK_ISSUER or not CLERK_AUTHORIZED_PARTIES:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Clerk authentication is not configured on the API.",
        )

    try:
        signing_key = await asyncio.to_thread(
            clerk_jwks_client.get_signing_key_from_jwt,
            token,
        )
    except PyJWKClientConnectionError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Clerk token verification is temporarily unavailable.",
        ) from exc
    except PyJWKClientError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required.",
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc
    except (jwt.InvalidTokenError, urllib.error.URLError, TimeoutError) as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required.",
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc

    unauthorized = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Authentication required.",
        headers={"WWW-Authenticate": "Bearer"},
    )
    try:
        payload = jwt.decode(
            token,
            signing_key.key,
            algorithms=["RS256"],
            issuer=CLERK_ISSUER,
            options={"require": ["exp", "iat", "iss", "sub"]},
        )
    except jwt.InvalidTokenError as exc:
        raise unauthorized from exc

    if payload.get("azp") not in CLERK_AUTHORIZED_PARTIES or not isinstance(payload.get("sub"), str):
        raise unauthorized
    return payload


async def _get_verified_clerk_email(clerk_user_id: str) -> str:
    if not CLERK_SECRET_KEY:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Clerk user linking is not configured on the API.",
        )

    try:
        async with httpx.AsyncClient(
            headers={"Authorization": f"Bearer {CLERK_SECRET_KEY}"},
            timeout=10,
        ) as client:
            response = await client.get(f"https://api.clerk.com/v1/users/{clerk_user_id}")
    except httpx.HTTPError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Clerk user lookup is temporarily unavailable.",
        ) from exc

    if response.status_code == status.HTTP_404_NOT_FOUND:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Authentication required.")
    if response.status_code == status.HTTP_429_TOO_MANY_REQUESTS or response.status_code >= 500:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Clerk user lookup is temporarily unavailable.",
        )
    if response.status_code != status.HTTP_200_OK:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Clerk user lookup could not be completed.",
        )

    try:
        clerk_user = response.json()
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Clerk returned an invalid user profile.",
        ) from exc

    if not isinstance(clerk_user, dict):
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Clerk returned an invalid user profile.",
        )
    primary_email_id = clerk_user.get("primary_email_address_id")
    email_addresses = clerk_user.get("email_addresses")
    if isinstance(email_addresses, list):
        for address in email_addresses:
            verification = address.get("verification") if isinstance(address, dict) else None
            if (
                isinstance(address, dict)
                and address.get("id") == primary_email_id
                and isinstance(verification, dict)
                and verification.get("status") == "verified"
                and isinstance(address.get("email_address"), str)
            ):
                return address["email_address"].strip().lower()

    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="A verified primary email address is required for a workspace account.",
    )


async def get_clerk_hr_user(token: str, db: AsyncSession) -> HRUser:
    payload = await _decode_clerk_session_token(token)
    clerk_user_id = payload["sub"]
    user = await db.scalar(select(HRUser).where(HRUser.clerk_user_id == clerk_user_id))
    if user is not None:
        if is_admin(user) and await _get_verified_clerk_email(clerk_user_id) != user.email.strip().lower():
            raise HTTPException(status_code=403, detail="Use the configured verified administrator email.")
        return user

    email = await _get_verified_clerk_email(clerk_user_id)
    user = await db.scalar(select(HRUser).where(HRUser.email == email))
    if user is not None and user.clerk_user_id not in {None, clerk_user_id}:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This HR account is already linked to a different Clerk user.",
        )
    if user is None:
        user = HRUser(email=email, clerk_user_id=clerk_user_id)
        db.add(user)
    else:
        user.clerk_user_id = clerk_user_id

    try:
        await db.commit()
        await db.refresh(user)
    except IntegrityError as exc:
        await db.rollback()
        user = await db.scalar(select(HRUser).where(HRUser.clerk_user_id == clerk_user_id))
        if user is None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="This email address is already linked to another HR account.",
            ) from exc
    return user


async def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    db: AsyncSession = Depends(get_db),
) -> HRUser:
    if credentials is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return await get_clerk_hr_user(credentials.credentials, db)


def is_admin(user: HRUser) -> bool:
    return user.email.strip().lower() in ADMIN_EMAILS


def workspace_role(user: HRUser) -> str:
    return "admin" if is_admin(user) else user.role or "hr"


def workspace_user_read(user: HRUser) -> UserRead:
    admin = is_admin(user)
    return UserRead(
        id=user.id,
        email=user.email,
        created_at=user.created_at,
        role=workspace_role(user),
        access_status="approved" if admin else user.access_status,
    )


async def require_admin(user: HRUser = Depends(get_current_user)) -> HRUser:
    if not is_admin(user):
        raise HTTPException(status_code=403, detail="Administrator access is required.")
    return user


async def require_workspace_access(user: HRUser = Depends(get_current_user)) -> HRUser:
    if not is_admin(user) and user.access_status != "approved":
        raise HTTPException(status_code=403, detail="An administrator must approve your workspace account.")
    return user


async def require_forms_access(user: HRUser = Depends(require_workspace_access)) -> HRUser:
    if workspace_role(user) == "af":
        raise HTTPException(status_code=403, detail="This workspace action requires HR or administrator access.")
    return user
