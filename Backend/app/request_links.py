import asyncio
from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, Depends, File, HTTPException, Request, Response, UploadFile
from fastapi.security import HTTPAuthorizationCredentials
from pydantic import BaseModel, EmailStr
from sqlalchemy import select
from sqlalchemy.dialects.sqlite import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.email_access import (
    LINK_LIFETIME, PRIVATE_HEADERS, SESSION_COOKIE, VerifyEmailCode, link_token,
    request_email_code, require_email_access, verify_email_code,
)
from app.invitations import EmailConfigurationError, EmailDeliveryError, hash_invitation_token, new_invitation_token, send_request_invitation
from app.localization import current_language
from app.models import Dossier, Form, HRUser, RequestInvitation, TemplateWorkflow
from app.schemas import SubmissionCreate
from app.security import bearer_scheme, get_current_user
from app.workflows import (
    add_attachment, attachment_response, attachments_for, change_dossier, edit_access, event, new_dossier, private,
    remove_attachment, save_dossier, submit_dossier,
)

router = APIRouter(prefix="/api")
REQUEST_COOKIE_PATH = "/api/public/request"


class RequestRecipient(BaseModel):
    email: EmailStr


@router.post("/templates/{form_id}/invite", status_code=201)
async def invite_requester(form_id: str, payload: RequestRecipient, user: HRUser = Depends(get_current_user),
                           db: AsyncSession = Depends(get_db)):
    await edit_access(db, user, form_id)
    email = payload.email.lower()
    # Reserve this recipient before checking for an existing invitation, so duplicate
    # sends reuse the same draft even when two editors submit at the same time.
    await db.execute(insert(HRUser).values(email=email).on_conflict_do_nothing(index_elements=[HRUser.email]))
    recipient = await db.scalar(select(HRUser).where(HRUser.email == email))
    draft = (await db.execute(
        select(Dossier, RequestInvitation).join(RequestInvitation, RequestInvitation.dossier_id == Dossier.id)
        .where(Dossier.form_id == form_id, Dossier.requester_id == recipient.id, Dossier.state == "draft")
        .order_by(Dossier.created_at.desc()).limit(1)
    )).one_or_none()
    now = datetime.now(UTC)
    token = new_invitation_token()
    if draft is None:
        dossier = await new_dossier(db, form_id, recipient)
        db.add(dossier)
        await db.flush()
        invitation = RequestInvitation(dossier_id=dossier.id)
        db.add(invitation)
    else:
        dossier, invitation = draft
        if now - invitation.sent_at.replace(tzinfo=UTC) < timedelta(minutes=1):
            raise HTTPException(429, "Wait one minute before sending another invitation for this draft.")
        await change_dossier(db, dossier)
    invitation.token_hash = hash_invitation_token(token)
    invitation.expires_at = now + LINK_LIFETIME
    invitation.sent_at = now
    dossier.language = current_language.get()
    event(db, dossier, "request_invitation_created", user.email, email)
    await db.commit()
    try:
        await asyncio.to_thread(send_request_invitation, email, token, language=dossier.language)
    except (EmailConfigurationError, EmailDeliveryError):
        sent = False
        event(db, dossier, "request_invitation_failed", email)
    else:
        sent = True
        event(db, dossier, "request_invitation_sent", email)
    await db.commit()
    return {"sent": sent}


async def request_invitation(db: AsyncSession, token: str) -> Dossier:
    dossier = await db.scalar(
        select(Dossier).join(RequestInvitation, RequestInvitation.dossier_id == Dossier.id)
        .where(RequestInvitation.token_hash == hash_invitation_token(token),
               RequestInvitation.expires_at > datetime.now(UTC), Dossier.state == "draft")
    )
    if dossier is None:
        raise HTTPException(404, "This form link has expired, been replaced, or already been submitted.", headers=PRIVATE_HEADERS)
    return dossier


async def verified_request(request: Request, credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
                           db: AsyncSession = Depends(get_db)) -> Dossier:
    token = link_token(credentials)
    dossier = await request_invitation(db, token)
    await require_email_access(db, request, token)
    return dossier


async def invited_requester(dossier: Dossier = Depends(verified_request), db: AsyncSession = Depends(get_db)) -> HRUser:
    return await db.get(HRUser, dossier.requester_id)


@router.post("/public/request/code", status_code=202)
async def send_request_code(response: Response, credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
                            db: AsyncSession = Depends(get_db)):
    private(response)
    token = link_token(credentials)
    dossier = await request_invitation(db, token)
    return await request_email_code(db, token, dossier.requester_email)


@router.post("/public/request/verify", status_code=204)
async def verify_request_code(payload: VerifyEmailCode, response: Response,
                              credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
                              db: AsyncSession = Depends(get_db)):
    private(response)
    token = link_token(credentials)
    await request_invitation(db, token)
    await verify_email_code(db, token, payload.code, response, cookie_path=REQUEST_COOKIE_PATH)


@router.get("/public/request")
async def view_request(response: Response, dossier: Dossier = Depends(verified_request), db: AsyncSession = Depends(get_db)):
    private(response)
    form = await db.get(Form, dossier.form_id)
    workflow = await db.get(TemplateWorkflow, dossier.form_id)
    return {"title": form.title, "description": form.description, "fields": form.form_fields,
            "responses": dossier.responses, "attachments": await attachments_for(db, dossier.id),
            "allow_attachments": workflow.allow_attachments, "email": dossier.requester_email}


@router.put("/public/request")
async def save_request(payload: SubmissionCreate, response: Response, dossier: Dossier = Depends(verified_request),
                       requester: HRUser = Depends(invited_requester), db: AsyncSession = Depends(get_db)):
    private(response)
    return await save_dossier(dossier.id, payload, requester, db)


@router.post("/public/request/submit")
async def submit_request(payload: SubmissionCreate, response: Response, dossier: Dossier = Depends(verified_request),
                         requester: HRUser = Depends(invited_requester), db: AsyncSession = Depends(get_db)):
    private(response)
    result = await submit_dossier(dossier.id, payload, requester, db)
    response.delete_cookie(SESSION_COOKIE, path=REQUEST_COOKIE_PATH)
    return result


@router.post("/public/request/attachments", status_code=201)
async def add_request_attachment(response: Response, field_name: str | None = None, file: UploadFile = File(...),
                                 dossier: Dossier = Depends(verified_request), requester: HRUser = Depends(invited_requester),
                                 db: AsyncSession = Depends(get_db)):
    private(response)
    return await add_attachment(dossier.id, field_name, file, requester, db)


@router.get("/public/request/attachments/{attachment_id}")
async def get_request_attachment(attachment_id: str, dossier: Dossier = Depends(verified_request),
                                 db: AsyncSession = Depends(get_db)):
    return await attachment_response(db, dossier, attachment_id)


@router.delete("/public/request/attachments/{attachment_id}", status_code=204)
async def delete_request_attachment(attachment_id: str, response: Response, dossier: Dossier = Depends(verified_request),
                                    requester: HRUser = Depends(invited_requester), db: AsyncSession = Depends(get_db)):
    private(response)
    await remove_attachment(dossier.id, attachment_id, requester, db)
