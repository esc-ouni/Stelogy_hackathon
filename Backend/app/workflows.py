"""Template publication, requester dossiers, and approval and signature access."""
import asyncio
import hashlib
import json
import logging
from io import BytesIO
from datetime import UTC, datetime, timedelta
from typing import Annotated, Literal
from urllib.parse import quote

import httpx
from fastapi import APIRouter, Depends, File, HTTPException, Request, Response, UploadFile
from fastapi.security import HTTPAuthorizationCredentials
from pypdf import PdfReader
from pypdf.errors import PyPdfError
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import false, func, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased, defer

from app.database import get_db
from app.documents import document_request
from app.email_access import (
    LINK_LIFETIME, PRIVATE_HEADERS, SESSION_COOKIE, VerifyEmailCode, link_token,
    request_email_code, require_email_access, verify_email_code,
)
from app.invitations import (
    EmailConfigurationError,
    EmailDeliveryError,
    hash_invitation_token,
    new_invitation_token,
    send_dossier_notification,
    send_signature_invitation,
)
from app.models import Dossier, DossierAttachment, DossierEvent, Form, FormGenerationJob, HRUser, SignatureStep, TemplateWorkflow
from app.localization import current_language
from app.pagination import PageParams
from app.roles import configured_for, roles_for
from app.schemas import FormContent, RuleEvidence, SubmissionCreate
from app.validation import responses_with_defaults, validate_submission, validate_template_fields
from app.security import bearer_scheme, get_current_user

ATTACHMENT_LIMIT = 5 * 1024 * 1024
MAX_ATTACHMENTS = 5
SIGNATURE_COOKIE_PATH = "/api/public/signature"
audit_log = logging.getLogger("uvicorn.error").getChild("rhflow.audit")


class Signer(BaseModel):
    source: str = ""
    evidence: Literal["explicit", "inferred", "uncertain"] = "uncertain"
    role: str = Field(max_length=100)
    name: str = Field(max_length=100)
    email: EmailStr | Literal[""]
    order_evidence: RuleEvidence | None = None


class TemplateEdit(FormContent):
    validator_email: EmailStr | Literal[""]
    validator_name: str = Field(default="", max_length=100)
    validator_role: str = Field(default="", max_length=100)
    signers: list[Signer] = Field(max_length=30)
    managers: list[EmailStr] = Field(default_factory=list, max_length=30)
    allow_attachments: bool = False


class PublishConfirmation(BaseModel):
    confirmed: Literal[True]
    reviewed: str


class DossierCreate(BaseModel):
    form_id: str


class Decision(BaseModel):
    action: Literal["approve", "refuse"]


class SignatureDecision(BaseModel):
    action: Literal["sign", "refuse"]
    reason: str = Field(default="", max_length=800)


def normalized(email: str) -> str:
    return email.lower()


def signers_configured(signers: list[dict]) -> bool:
    return bool(signers) and all(
        all(signer.get(key, "").strip() for key in ("role", "name", "email")) for signer in signers
    )


def template_data(form: Form, workflow: TemplateWorkflow | None) -> dict:
    data = {
        "id": form.id,
        "title": form.title,
        "description": form.description,
        "has_source": bool(form.source_job_id),
        "fields": form.form_fields,
        "status": form.status,
        "version": workflow.version if workflow else None,
        "validator_email": workflow.validator_email if workflow else "",
        "validator_name": workflow.validator_name if workflow else "",
        "validator_role": workflow.validator_role if workflow else "",
        "validator_proposal": workflow.validator_proposal if workflow else None,
        "signers": workflow.signers if workflow else [],
        "managers": workflow.managers if workflow else [],
        "allow_attachments": workflow.allow_attachments if workflow else False,
    }
    return {**data, "reviewed": fingerprint(data)}


def template_management_scope(user: HRUser, roles: list[str]):
    access = [Form.owner_id == user.id] if {"template_admin", "hr_manager"}.intersection(roles) else []
    if "hr_manager" in roles:
        managers = func.json_each(TemplateWorkflow.managers).table_valued("value")
        access.append(select(1).select_from(managers).where(managers.c.value == user.email).exists())
    return or_(false(), *access)


async def edit_access(db: AsyncSession, user: HRUser, form_id: str) -> tuple[Form, TemplateWorkflow | None]:
    row = (await db.execute(
        select(Form, TemplateWorkflow)
        .outerjoin(TemplateWorkflow, TemplateWorkflow.form_id == Form.id)
        .where(Form.id == form_id, template_management_scope(user, roles_for(user)))
    )).one_or_none()
    if row is None:
        raise HTTPException(404, "Template not found.")
    return row[0], row[1]


def latest_published():
    newer = aliased(TemplateWorkflow)
    newer_form = aliased(Form)
    has_newer = (
        select(1).select_from(newer)
        .join(newer_form, newer_form.id == newer.form_id)
        .where(
            newer.family_id == TemplateWorkflow.family_id,
            newer.version > TemplateWorkflow.version,
            newer_form.status == "approved",
        )
        .exists()
    )
    return (
        select(TemplateWorkflow.form_id, TemplateWorkflow.validator_email)
        .join(Form, Form.id == TemplateWorkflow.form_id)
        .where(Form.status == "approved", ~has_newer)
    )


async def dossier_access(db: AsyncSession, user: HRUser, dossier: Dossier) -> tuple[bool, bool, bool]:
    own = dossier.requester_id == user.id
    if dossier.state == "draft":
        return own, False, False
    roles = roles_for(user)
    reviewing = user.email == dossier.validator_email and "validator" in roles
    managing = False
    if "hr_manager" in roles:
        managing = (await db.scalar(
            select(Form.id)
            .outerjoin(TemplateWorkflow, TemplateWorkflow.form_id == Form.id)
            .where(Form.id == dossier.form_id, template_management_scope(user, roles))
        )) is not None
    return own, reviewing, managing


async def get_dossier(db: AsyncSession, user: HRUser, dossier_id: str) -> tuple[Dossier, tuple[bool, bool, bool]]:
    dossier = await db.get(Dossier, dossier_id)
    if dossier is not None:
        access = await dossier_access(db, user, dossier)
        if any(access):
            return dossier, access
    raise HTTPException(404, "Dossier not found.")


async def change_dossier(db: AsyncSession, dossier: Dossier, *, guard=None, **values) -> None:
    conditions = [Dossier.id == dossier.id, Dossier.revision == dossier.revision]
    if guard is not None:
        conditions.append(guard)
    result = await db.execute(
        update(Dossier)
        .where(*conditions)
        .values(revision=Dossier.revision + 1, **values)
        .execution_options(synchronize_session=False)
    )
    if result.rowcount != 1:
        raise HTTPException(409, "The dossier changed. Reload it and try again.")
    await db.refresh(dossier)


def event(db: AsyncSession, dossier: Dossier, action: str, actor: str, detail: str = "") -> None:
    db.add(DossierEvent(dossier_id=dossier.id, action=action, actor=actor, detail=detail))


async def attachments_for(db: AsyncSession, dossier_id: str) -> list[dict]:
    rows = await db.execute(
        select(DossierAttachment.id, DossierAttachment.filename, DossierAttachment.digest, DossierAttachment.field_name)
        .where(DossierAttachment.dossier_id == dossier_id).order_by(DossierAttachment.id)
    )
    return [dict(row._mapping) for row in rows]


def fingerprint(value: dict) -> str:
    encoded = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(encoded.encode()).hexdigest()


def verified_snapshot(dossier: Dossier) -> dict:
    if dossier.snapshot is None or dossier.digest != fingerprint(dossier.snapshot):
        raise HTTPException(409, "The frozen dossier could not be verified.")
    return dossier.snapshot


def check_signer(snapshot: dict, step: SignatureStep | None) -> None:
    signers = snapshot["signers"]
    if step is None or not 0 <= step.position < len(signers) or any(
        getattr(step, key) != signers[step.position][key] for key in ("role", "name", "email")
    ):
        raise HTTPException(409, "The signer does not match the frozen workflow.")


def signature_digest(dossier: Dossier, step: SignatureStep) -> str:
    return fingerprint({
        "snapshot": dossier.digest, "dossier": dossier.id, "position": step.position, "recipient": step.email,
        "decision": step.decision, "decided_at": step.decided_at.replace(tzinfo=UTC).isoformat(),
    })


def verify_signature_steps(dossier: Dossier, snapshot: dict, steps: list[SignatureStep]) -> None:
    if len(steps) != len(snapshot["signers"]) or (dossier.state == "completed" and any(
        step.decision != "sign" or step.decided_at is None for step in steps
    )):
        raise HTTPException(409, "The signature record does not match the frozen workflow.")
    for step in steps:
        check_signer(snapshot, step)
        if (step.decision_digest or (snapshot.get("signature_proof") and step.decision)) and (
            step.decided_at is None or step.decision_digest != signature_digest(dossier, step)
        ):
            raise HTTPException(409, "A signature decision could not be verified.")
    if dossier.state == "awaiting_signature" and (
        dossier.active_step is None or not 0 <= dossier.active_step < len(steps) or any(
            step.decision != ("sign" if step.position < dossier.active_step else None) for step in steps
        )
    ):
        raise HTTPException(409, "The active step does not match the recorded decisions.")


async def signature_steps_for(db: AsyncSession, dossier_id: str) -> list[SignatureStep]:
    return list(await db.scalars(select(SignatureStep).where(
        SignatureStep.dossier_id == dossier_id
    ).order_by(SignatureStep.position)))


def pending_notification(dossier: Dossier, steps: list[SignatureStep], history: list[DossierEvent]) -> dict | None:
    if dossier.state == "awaiting_validation":
        actions = {
            "validation_notification_requested": "pending", "notification_sent": "sent", "notification_failed": "failed",
        }
        status = next((actions[event.action] for event in reversed(history) if event.action in actions), "pending")
        return {"kind": "validation", "status": status, "expires_at": None}
    if dossier.state == "awaiting_signature" and dossier.active_step is not None:
        step = steps[dossier.active_step]
        expires_at = step.expires_at.replace(tzinfo=UTC) if step.expires_at else None
        actions = {
            "signature_invitation_created": "pending", "signature_invitation_sent": "sent",
            "signature_delivery_failed": "failed",
        }
        status = next((actions[event.action] for event in reversed(history)
                       if event.action in actions and event.detail == str(step.position + 1)), "pending")
        if expires_at is not None and expires_at <= datetime.now(UTC):
            status = "expired"
        return {"kind": "signature", "status": status, "expires_at": expires_at}
    return None


async def notify(db: AsyncSession, dossier: Dossier, recipient: str, subject: str) -> None:
    try:
        await asyncio.to_thread(send_dossier_notification, recipient, dossier.id, subject, language=dossier.language)
    except (EmailConfigurationError, EmailDeliveryError):
        event(db, dossier, "notification_failed", recipient, subject)
    else:
        event(db, dossier, "notification_sent", recipient, subject)
    await db.commit()


def claim_signature(db: AsyncSession, dossier: Dossier, step: SignatureStep) -> str:
    token = new_invitation_token()
    step.token_hash = hash_invitation_token(token)
    step.expires_at = datetime.now(UTC) + LINK_LIFETIME
    event(db, dossier, "signature_invitation_created", step.email, str(step.position + 1))
    return token


async def deliver_signature(db: AsyncSession, dossier: Dossier, step: SignatureStep, token: str) -> None:
    try:
        await asyncio.to_thread(send_signature_invitation, step.email, token, language=dossier.language)
    except (EmailConfigurationError, EmailDeliveryError):
        action = "signature_delivery_failed"
    else:
        action = "signature_invitation_sent"
    event(db, dossier, action, step.email, str(step.position + 1))
    await db.commit()


async def signature_invitation(db: AsyncSession, token: str) -> tuple[Dossier, SignatureStep]:
    step = await db.scalar(select(SignatureStep).where(
        SignatureStep.token_hash == hash_invitation_token(token)
    ))
    if step is None or step.expires_at is None:
        raise HTTPException(404, "Signature link is unavailable.", headers=PRIVATE_HEADERS)
    if step.expires_at.replace(tzinfo=UTC) <= datetime.now(UTC):
        raise HTTPException(404, "This signature link has expired. Ask the workflow owner for a new link.",
                            headers=PRIVATE_HEADERS)
    dossier = await db.get(Dossier, step.dossier_id)
    if dossier is None or dossier.state != "awaiting_signature" or dossier.active_step != step.position or step.decision:
        raise HTTPException(409, "This signature step is closed.", headers=PRIVATE_HEADERS)
    return dossier, step


async def active_signature(db: AsyncSession, request: Request, token: str):
    dossier, step = await signature_invitation(db, token)
    await require_email_access(db, request, token)
    snapshot = verified_snapshot(dossier)
    steps = await signature_steps_for(db, dossier.id)
    verify_signature_steps(dossier, snapshot, steps)
    return dossier, step, snapshot, steps


def private(response: Response) -> None:
    response.headers.update(PRIVATE_HEADERS)


def check_pdf(data: bytes) -> None:
    try:
        reader = PdfReader(BytesIO(data), strict=True)
        if reader.is_encrypted or not len(reader.pages):
            raise ValueError("Unreadable PDF")
    except (PyPdfError, ValueError, TypeError, KeyError, IndexError, OSError, RecursionError, OverflowError) as exc:
        raise HTTPException(422, "Upload a readable, unencrypted PDF with at least one page.") from exc


async def attachment_response(db: AsyncSession, dossier: Dossier, attachment_id: str) -> Response:
    attachment = await db.scalar(select(DossierAttachment).where(
        DossierAttachment.id == attachment_id, DossierAttachment.dossier_id == dossier.id
    ))
    if attachment is None:
        raise HTTPException(404, "Attachment not found.")
    filename = attachment.filename
    if dossier.snapshot is not None:
        frozen = next((entry for entry in verified_snapshot(dossier)["attachments"] if entry["id"] == attachment_id), None)
        if frozen is None or frozen["digest"] != hashlib.sha256(attachment.content).hexdigest():
            raise HTTPException(409, "The frozen attachment could not be verified.")
        filename = frozen["filename"]
    response = Response(attachment.content, media_type="application/pdf", headers={
        "Content-Disposition": f"attachment; filename*=UTF-8''{quote(filename, safe='')}",
        "X-Content-Type-Options": "nosniff",
    })
    private(response)
    return response


router = APIRouter(prefix="/api")

@router.get("/templates")
async def templates(
    page: Annotated[PageParams, Depends()], drafts: bool = False,
    user: HRUser = Depends(get_current_user), db: AsyncSession = Depends(get_db),
):
    latest = latest_published().subquery()
    can_request = latest.c.form_id.is_not(None)
    can_edit = template_management_scope(user, roles_for(user))
    query = (
        select(
            Form.id, Form.title, Form.status, TemplateWorkflow.version,
            can_request.label("can_request"), can_edit.label("can_edit"),
        )
        .outerjoin(TemplateWorkflow, TemplateWorkflow.form_id == Form.id)
        .outerjoin(latest, latest.c.form_id == Form.id)
        .where(or_(can_request, can_edit))
    )
    if drafts:
        query = query.where(Form.status == "pending_review", can_edit)
    rows = await db.execute(page.apply(query, Form))
    return [dict(row) for row in rows.mappings()]

@router.get("/templates/{form_id}")
async def template(form_id: str, user: HRUser = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    form, workflow = await edit_access(db, user, form_id)
    return template_data(form, workflow)

async def template_source(db: AsyncSession, user: HRUser, form_id: str) -> FormGenerationJob:
    form, _ = await edit_access(db, user, form_id)
    job = await db.get(FormGenerationJob, form.source_job_id) if form.source_job_id else None
    if job is None or not job.document_data:
        raise HTTPException(404, "Source file unavailable.")
    audit_log.info("template_source_read user=%s template=%s", user.id, form_id)
    return job


@router.get("/templates/{form_id}/source")
async def download_source(form_id: str, user: HRUser = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    job = await template_source(db, user, form_id)
    return Response(job.document_data, media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                    headers={"Cache-Control": "no-store", "Content-Disposition": f"attachment; filename*=UTF-8''{quote(job.source_filename, safe='')}"})


@router.get("/templates/{form_id}/source-text")
async def preview_source(form_id: str, response: Response, user: HRUser = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    job = await template_source(db, user, form_id)
    try:
        result = await document_request("/api/documents/extract", job.source_filename, job.document_data, timeout=20)
        if result.is_success:
            source = result.json()["text"]
            if isinstance(source, str):
                private(response)
                return {"text": source}
    except (httpx.HTTPError, ValueError, KeyError, TypeError):
        pass
    raise HTTPException(422, "The source preview is unavailable. Download the original Word file to review it.")

@router.put("/templates/{form_id}")
async def save_template(form_id: str, payload: TemplateEdit, user: HRUser = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    form, workflow = await edit_access(db, user, form_id)
    if form.status == "approved":
        family_id = workflow.family_id if workflow else form.id
        if workflow and not await db.scalar(latest_published().where(TemplateWorkflow.form_id == form.id)):
            raise HTTPException(409, "Open the current published version to create a revision.")
        draft = await db.scalar(select(Form).join(TemplateWorkflow, TemplateWorkflow.form_id == Form.id).where(
            TemplateWorkflow.family_id == family_id, Form.status == "pending_review"
        ))
        if draft is not None:
            raise HTTPException(409, "A revision draft already exists. Open it from Templates.")
        version = (workflow.version if workflow else 1) + 1
        form = Form(owner_id=form.owner_id, source_job_id=form.source_job_id, title=payload.title, description=payload.description, form_fields=[])
        db.add(form)
        await db.flush()
        workflow = TemplateWorkflow(form_id=form.id, family_id=family_id, version=version,
                                    validator_proposal=workflow.validator_proposal if workflow else None)
        db.add(workflow)
    else:
        guard = await db.execute(update(Form).where(
            Form.id == form_id, Form.status == "pending_review"
        ).values(status="pending_review"))
        if guard.rowcount != 1:
            raise HTTPException(409, "This draft was published. Reload the template.")
        if workflow is None:
            workflow = TemplateWorkflow(form_id=form.id, family_id=form.id, version=1)
            db.add(workflow)
    form.title = payload.title
    form.description = payload.description
    form.form_fields = [field.model_dump() for field in payload.fields]
    workflow.validator_email = normalized(payload.validator_email)
    workflow.validator_name = payload.validator_name.strip()
    workflow.validator_role = payload.validator_role.strip()
    workflow.signers = [
        {**signer.model_dump(), "email": normalized(signer.email)} for signer in payload.signers
    ]
    workflow.managers = sorted({normalized(email) for email in payload.managers})
    workflow.allow_attachments = payload.allow_attachments
    if form.owner_id != user.id and user.email not in workflow.managers:
        raise HTTPException(422, "Keep your email in the assigned manager list when editing a shared template.")
    try:
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        raise HTTPException(409, "A version of this template was saved concurrently.") from exc
    return template_data(form, workflow)

@router.post("/templates/{form_id}/publish")
async def publish_template(form_id: str, payload: PublishConfirmation, user: HRUser = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    form, workflow = await edit_access(db, user, form_id)
    if form.status != "pending_review" or workflow is None:
        raise HTTPException(409, "Save a template draft with a workflow before publishing.")
    if payload.reviewed != template_data(form, workflow)["reviewed"]:
        raise HTTPException(409, "This draft changed since you reviewed it. Reload before publishing.")
    if not configured_for(workflow.validator_email, "validator"):
        raise HTTPException(422, "Choose an email configured as a form validator.")
    if any(not configured_for(email, "hr_manager") for email in workflow.managers):
        raise HTTPException(422, "Every assigned manager must have the HR manager role.")
    if not signers_configured(workflow.signers):
        raise HTTPException(422, "Each signature step needs a confirmed role, name and email address.")
    validate_template_fields(form.form_fields)
    reviewed = template_data(form, workflow)["reviewed"]
    guard = await db.execute(update(Form).where(
        Form.id == form_id, Form.status == "pending_review", Form.form_fields == form.form_fields,
        Form.title == form.title, Form.description == form.description
    ).values(status="approved").execution_options(synchronize_session=False))
    if guard.rowcount != 1:
        raise HTTPException(409, "This draft changed. Reload it before publishing.")
    await db.refresh(workflow)
    if reviewed != template_data(form, workflow)["reviewed"]:
        raise HTTPException(409, "The configured workflow changed. Review it before publishing.")
    await db.refresh(form)
    form.approved_at = datetime.now(UTC)
    await db.commit()
    return template_data(form, workflow)

@router.post("/dossiers", status_code=201)
async def create_dossier(payload: DossierCreate, user: HRUser = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    dossier = await new_dossier(db, payload.form_id, user)
    db.add(dossier)
    await db.commit()
    return {"id": dossier.id}


async def new_dossier(db: AsyncSession, form_id: str, requester: HRUser) -> Dossier:
    published = (await db.execute(latest_published().where(TemplateWorkflow.form_id == form_id))).one_or_none()
    if published is None:
        raise HTTPException(404, "Published template not found.")
    return Dossier(form_id=published.form_id, requester_id=requester.id, requester_email=requester.email,
                   validator_email=published.validator_email, language=current_language.get())

@router.get("/dossiers")
async def dossiers(page: Annotated[PageParams, Depends()], user: HRUser = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    roles = roles_for(user)
    access = [Dossier.requester_id == user.id]
    reviewing = false()
    if "validator" in roles:
        reviewing = Dossier.validator_email == user.email
        access.append((Dossier.state != "draft") & reviewing)
    if "hr_manager" in roles:
        access.append((Dossier.state != "draft") & template_management_scope(user, roles))
    query = select(
        Dossier.id, Form.title, Dossier.state,
        (reviewing & (Dossier.state == "awaiting_validation")).label("assigned_review"),
    ).join(Form, Form.id == Dossier.form_id)
    if "hr_manager" in roles:
        query = query.outerjoin(TemplateWorkflow, TemplateWorkflow.form_id == Form.id)
    rows = await db.execute(page.apply(query.where(or_(*access)), Dossier))
    return [dict(row) for row in rows.mappings()]

@router.get("/dossiers/{dossier_id}")
async def read_dossier(dossier_id: str, response: Response, user: HRUser = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    private(response)
    dossier, (own, reviewing, managing) = await get_dossier(db, user, dossier_id)
    form = await db.get(Form, dossier.form_id)
    workflow = await db.get(TemplateWorkflow, dossier.form_id)
    snapshot = verified_snapshot(dossier) if dossier.snapshot else None
    history = list(await db.scalars(select(DossierEvent).where(DossierEvent.dossier_id == dossier.id).order_by(DossierEvent.id)))
    steps = await signature_steps_for(db, dossier.id)
    if snapshot is not None:
        verify_signature_steps(dossier, snapshot, steps)
    audit_log.info("dossier_read user=%s dossier=%s", user.id, dossier.id)
    return {
        "id": dossier.id, "title": form.title, "description": form.description, "fields": form.form_fields,
        "state": dossier.state, "responses": dossier.responses, "version": workflow.version,
        "attachments": snapshot["attachments"] if snapshot is not None else await attachments_for(db, dossier.id),
        "allow_attachments": workflow.allow_attachments,
        "can_edit": own and dossier.state == "draft",
        "can_review": reviewing and dossier.state == "awaiting_validation",
        "can_resend": (reviewing or managing) and dossier.state in {"awaiting_validation", "awaiting_signature"},
        "can_cancel": managing and dossier.state in {"awaiting_validation", "awaiting_signature"},
        "digest": dossier.digest, "snapshot": snapshot,
        "active_step": dossier.active_step,
        "notification": pending_notification(dossier, steps, history),
        "steps": [{"role": step.role, "name": step.name, "decision": step.decision, "decided_at": step.decided_at.replace(tzinfo=UTC) if step.decided_at else None} for step in steps],
        "history": [{"action": item.action, "actor": item.actor, "detail": item.detail, "at": item.created_at.replace(tzinfo=UTC)} for item in history],
    }

@router.put("/dossiers/{dossier_id}")
async def save_dossier(dossier_id: str, payload: SubmissionCreate, user: HRUser = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    dossier, (own, _, _) = await get_dossier(db, user, dossier_id)
    if not own or dossier.state != "draft":
        raise HTTPException(403, "Only the requester can edit a draft.")
    form = await db.get(Form, dossier.form_id)
    if payload.responses.keys() - {field["name"] for field in form.form_fields}:
        raise HTTPException(422, "The draft contains unknown fields.")
    await change_dossier(db, dossier, responses=payload.responses)
    await db.commit()
    return {"state": dossier.state}

@router.post("/dossiers/{dossier_id}/attachments", status_code=201)
async def add_attachment(dossier_id: str, field_name: str | None = None, file: UploadFile = File(...), user: HRUser = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    dossier, (own, _, _) = await get_dossier(db, user, dossier_id)
    workflow = await db.get(TemplateWorkflow, dossier.form_id)
    form = await db.get(Form, dossier.form_id)
    allowed_fields = {field["name"] for field in form.form_fields if field["type"] == "attachment"}
    permitted = field_name in allowed_fields if field_name else workflow.allow_attachments
    if not own or dossier.state != "draft" or not permitted:
        raise HTTPException(403, "Attachments cannot be added to this dossier.")
    filename = (file.filename or "").replace("\\", "/").rsplit("/", 1)[-1]
    data = await file.read(ATTACHMENT_LIMIT + 1)
    if len(data) > ATTACHMENT_LIMIT:
        raise HTTPException(413, "A PDF attachment must be 5 MB or smaller.")
    if len(filename) > 255 or not filename.lower().endswith(".pdf") or not data.startswith(b"%PDF-"):
        raise HTTPException(422, "Upload a PDF attachment.")
    await asyncio.to_thread(check_pdf, data)
    await change_dossier(db, dossier)
    if len(await attachments_for(db, dossier.id)) >= MAX_ATTACHMENTS:
        raise HTTPException(422, "A dossier can contain up to five attachments.")
    attachment = DossierAttachment(dossier_id=dossier.id, field_name=field_name, filename=filename, content=data, digest=hashlib.sha256(data).hexdigest())
    db.add(attachment)
    await db.commit()
    return {"id": attachment.id}

@router.delete("/dossiers/{dossier_id}/attachments/{attachment_id}", status_code=204)
async def remove_attachment(dossier_id: str, attachment_id: str, user: HRUser = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    dossier, (own, _, _) = await get_dossier(db, user, dossier_id)
    if not own or dossier.state != "draft":
        raise HTTPException(403, "Only the requester can remove draft attachments.")
    attachment = await db.scalar(
        select(DossierAttachment)
        .options(defer(DossierAttachment.content))
        .where(DossierAttachment.id == attachment_id, DossierAttachment.dossier_id == dossier.id)
    )
    if attachment is None:
        raise HTTPException(404, "Attachment not found.")
    await change_dossier(db, dossier)
    await db.delete(attachment)
    await db.commit()

@router.get("/dossiers/{dossier_id}/attachments/{attachment_id}")
async def download_attachment(dossier_id: str, attachment_id: str, user: HRUser = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    dossier, _ = await get_dossier(db, user, dossier_id)
    response = await attachment_response(db, dossier, attachment_id)
    audit_log.info("attachment_read user=%s dossier=%s attachment=%s", user.id, dossier.id, attachment_id)
    return response

@router.post("/dossiers/{dossier_id}/submit")
async def submit_dossier(dossier_id: str, payload: SubmissionCreate | None = None, user: HRUser = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    dossier, (own, _, _) = await get_dossier(db, user, dossier_id)
    if not own or dossier.state != "draft":
        raise HTTPException(403, "Only the requester can submit a draft.")
    if not configured_for(dossier.validator_email, "validator"):
        raise HTTPException(409, "The assigned validator is unavailable. Contact HR.")
    workflow = await db.get(TemplateWorkflow, dossier.form_id)
    if workflow is None or not signers_configured(workflow.signers):
        raise HTTPException(409, "The published signing workflow is incomplete. Contact HR.")
    form = await db.get(Form, dossier.form_id)
    responses = responses_with_defaults(form.form_fields, payload.responses if payload is not None else dossier.responses)
    validate_submission(form, responses, await attachments_for(db, dossier.id))
    await change_dossier(db, dossier, responses=responses, state="awaiting_validation", language=current_language.get())
    event(db, dossier, "submitted", user.email)
    event(db, dossier, "validation_notification_requested", user.email)
    await db.commit()
    await notify(db, dossier, dossier.validator_email, "Dossier awaiting validation")
    return {"state": dossier.state}

@router.post("/dossiers/{dossier_id}/validate")
async def validate_dossier(dossier_id: str, payload: Decision, user: HRUser = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    dossier, (_, reviewing, _) = await get_dossier(db, user, dossier_id)
    if not reviewing:
        raise HTTPException(403, "Only the assigned validator can decide.")
    if dossier.state != "awaiting_validation":
        raise HTTPException(409, "This dossier is no longer awaiting validation.")
    workflow = await db.get(TemplateWorkflow, dossier.form_id)
    if workflow is None:
        raise HTTPException(409, "The published signing workflow is incomplete. Contact HR.")
    reviewer = " · ".join(filter(None, (workflow.validator_role, workflow.validator_name)))
    if payload.action == "refuse":
        await change_dossier(db, dossier, state="validation_refused")
        event(db, dossier, "validation_refused", user.email, reviewer)
        await db.commit()
        await notify(db, dossier, dossier.requester_email, "Dossier validation refused")
        return {"state": dossier.state}
    if not signers_configured(workflow.signers):
        raise HTTPException(409, "The published signing workflow is incomplete. Contact HR.")
    form = await db.get(Form, dossier.form_id)
    snapshot = {
        "title": form.title, "description": form.description, "version": workflow.version,
        "fields": form.form_fields, "responses": dossier.responses, "attachments": await attachments_for(db, dossier.id),
        "signers": workflow.signers, "validated_by": user.email,
        "validator_name": workflow.validator_name, "validator_role": workflow.validator_role,
        "validated_at": datetime.now(UTC).isoformat(), "signature_proof": 1,
    }
    await change_dossier(db, dossier, snapshot=snapshot, digest=fingerprint(snapshot), state="awaiting_signature", active_step=0)
    steps = [SignatureStep(dossier_id=dossier.id, position=index, role=signer["role"], name=signer["name"], email=signer["email"]) for index, signer in enumerate(workflow.signers)]
    db.add_all(steps)
    event(db, dossier, "validated", user.email, reviewer)
    token = claim_signature(db, dossier, steps[0])
    await db.commit()
    await deliver_signature(db, dossier, steps[0], token)
    return {"state": dossier.state}

@router.post("/dossiers/{dossier_id}/resend")
async def resend(dossier_id: str, user: HRUser = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    dossier, (_, reviewing, managing) = await get_dossier(db, user, dossier_id)
    if not (reviewing or managing):
        raise HTTPException(403, "Only the assigned validator or an authorized HR manager can resend a notification.")
    latest = await db.scalar(select(DossierEvent).where(
        DossierEvent.dossier_id == dossier.id,
        DossierEvent.action.in_(("signature_invitation_created", "validation_notification_requested", "notification_sent", "notification_failed")),
    ).order_by(DossierEvent.id.desc()).limit(1))
    if latest and datetime.now(UTC) - latest.created_at.replace(tzinfo=UTC) < timedelta(minutes=1):
        raise HTTPException(429, "Wait one minute before resending.")
    if dossier.state == "awaiting_validation":
        await change_dossier(db, dossier)
        event(db, dossier, "validation_notification_requested", user.email)
        await db.commit()
        await notify(db, dossier, dossier.validator_email, "Dossier awaiting validation")
    elif dossier.state == "awaiting_signature":
        step = await db.get(SignatureStep, (dossier.id, dossier.active_step))
        check_signer(verified_snapshot(dossier), step)
        await change_dossier(db, dossier)
        token = claim_signature(db, dossier, step)
        await db.commit()
        await deliver_signature(db, dossier, step, token)
    else:
        raise HTTPException(409, "This dossier has no pending step.")
    return {"state": dossier.state}

@router.post("/dossiers/{dossier_id}/cancel")
async def cancel(dossier_id: str, user: HRUser = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    dossier, (_, _, managing) = await get_dossier(db, user, dossier_id)
    if not managing:
        raise HTTPException(403, "Only an authorized HR manager can cancel a dossier.")
    if dossier.state not in {"awaiting_validation", "awaiting_signature"}:
        raise HTTPException(409, "This dossier cannot be cancelled.")
    step = await db.get(SignatureStep, (dossier.id, dossier.active_step)) if dossier.active_step is not None else None
    await change_dossier(db, dossier, state="cancelled", active_step=None)
    if step is not None:
        step.token_hash = None
    event(db, dossier, "cancelled", user.email)
    await db.commit()
    await notify(db, dossier, dossier.requester_email, "Dossier cancelled")
    return {"state": dossier.state}

@router.get("/dossiers/{dossier_id}/pdf")
async def download_pdf(dossier_id: str, user: HRUser = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    dossier, _ = await get_dossier(db, user, dossier_id)
    if dossier.state != "completed":
        raise HTTPException(409, "The PDF is available once every signer has signed.")
    snapshot = verified_snapshot(dossier)
    steps = await signature_steps_for(db, dossier.id)
    verify_signature_steps(dossier, snapshot, steps)
    from app.dossier_pdf import make_pdf
    data = await asyncio.to_thread(make_pdf, snapshot, steps, dossier.digest)
    response = Response(data, media_type="application/pdf", headers={
        "Content-Disposition": 'attachment; filename="dossier.pdf"',
        "X-Content-Type-Options": "nosniff",
    })
    private(response)
    audit_log.info("dossier_pdf_read user=%s dossier=%s", user.id, dossier.id)
    return response

@router.post("/public/signature/code", status_code=202)
async def send_signature_code(response: Response, credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme), db: AsyncSession = Depends(get_db)):
    private(response)
    token = link_token(credentials)
    _, step = await signature_invitation(db, token)
    return await request_email_code(db, token, step.email)


@router.post("/public/signature/verify", status_code=204)
async def verify_signature_code(payload: VerifyEmailCode, response: Response, credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme), db: AsyncSession = Depends(get_db)):
    private(response)
    token = link_token(credentials)
    await signature_invitation(db, token)
    await verify_email_code(db, token, payload.code, response, cookie_path=SIGNATURE_COOKIE_PATH)


@router.get("/public/signature")
async def view_signature(request: Request, response: Response, credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme), db: AsyncSession = Depends(get_db)):
    private(response)
    dossier, step, snapshot, _ = await active_signature(db, request, link_token(credentials))
    audit_log.info("signature_view dossier=%s step=%d", dossier.id, step.position + 1)
    return {key: snapshot[key] for key in ("title", "description", "fields", "responses", "attachments")} | {
        "name": step.name, "role": step.role, "email": step.email,
        "version": snapshot["version"], "digest": dossier.digest,
    }

@router.get("/public/signature/attachments/{attachment_id}")
async def signer_attachment(attachment_id: str, request: Request, credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme), db: AsyncSession = Depends(get_db)):
    dossier, step, _, _ = await active_signature(db, request, link_token(credentials))
    response = await attachment_response(db, dossier, attachment_id)
    audit_log.info("signature_attachment_read dossier=%s step=%d attachment=%s", dossier.id, step.position + 1, attachment_id)
    return response

@router.post("/public/signature")
async def decide_signature(payload: SignatureDecision, request: Request, response: Response, credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme), db: AsyncSession = Depends(get_db)):
    private(response)
    invitation_token = link_token(credentials)
    dossier, step, _, steps = await active_signature(db, request, invitation_token)
    next_step = steps[step.position + 1] if payload.action == "sign" and step.position + 1 < len(steps) else None
    state = "awaiting_signature" if next_step else "completed" if payload.action == "sign" else "signature_refused"
    active_token = select(SignatureStep.dossier_id).where(
        SignatureStep.dossier_id == dossier.id,
        SignatureStep.position == step.position,
        SignatureStep.token_hash == hash_invitation_token(invitation_token),
        SignatureStep.expires_at > datetime.now(UTC),
    ).exists()
    await change_dossier(
        db, dossier, guard=active_token, state=state,
        active_step=next_step.position if next_step else None,
    )
    step.decision = payload.action
    step.decided_at = datetime.now(UTC)
    step.decision_digest = signature_digest(dossier, step)
    step.token_hash = None
    detail = str(step.position + 1)
    if payload.action == "refuse" and payload.reason.strip():
        detail += f" · {payload.reason.strip()}"
    event(db, dossier, "signed" if payload.action == "sign" else "signature_refused", step.email, detail)
    token = claim_signature(db, dossier, next_step) if next_step else None
    await db.commit()
    response.delete_cookie(SESSION_COOKIE, path=SIGNATURE_COOKIE_PATH)
    if next_step:
        await deliver_signature(db, dossier, next_step, token)
    else:
        await notify(db, dossier, dossier.requester_email, "Dossier fully signed" if state == "completed" else "Dossier signature refused")
    return {"state": state}
