"""Template publication, requester dossiers, and approval and signature access."""
import asyncio
import hashlib
import json
from io import BytesIO
from datetime import UTC, datetime, timedelta
from typing import Literal
from urllib.parse import quote

from fastapi import APIRouter, Depends, File, HTTPException, Response, UploadFile
from fastapi.security import HTTPAuthorizationCredentials
from pypdf import PdfReader
from pypdf.errors import PyPdfError
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import func, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.invitations import (
    EmailConfigurationError,
    EmailDeliveryError,
    hash_invitation_token,
    new_invitation_token,
    send_dossier_notification,
    send_signature_invitation,
)
from app.models import Dossier, DossierAttachment, DossierEvent, Form, FormGenerationJob, HRUser, SignatureStep, TemplateWorkflow
from app.roles import configured_for, roles_for
from app.schemas import FormContent, SubmissionCreate
from app.validation import validate_submission
from app.security import bearer_scheme, get_current_user

ATTACHMENT_LIMIT = 5 * 1024 * 1024
MAX_ATTACHMENTS = 5
SIGNATURE_LIFETIME = timedelta(days=7)


class Signer(BaseModel):
    source: str = ""
    evidence: Literal["explicit", "inferred", "uncertain"] = "uncertain"
    role: str = Field(max_length=100)
    name: str = Field(max_length=100)
    email: EmailStr | Literal[""]


class TemplateEdit(FormContent):
    validator_email: EmailStr | Literal[""]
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
        "validator_proposal": workflow.validator_proposal if workflow else None,
        "signers": workflow.signers if workflow else [],
        "managers": workflow.managers if workflow else [],
        "allow_attachments": workflow.allow_attachments if workflow else False,
    }
    return {**data, "reviewed": fingerprint(data)}


def manages_template(user: HRUser, form: Form, workflow: TemplateWorkflow | None) -> bool:
    roles = roles_for(user)
    return (
        form.owner_id == user.id and bool({"template_admin", "hr_manager"}.intersection(roles))
        or "hr_manager" in roles and workflow is not None and user.email in workflow.managers
    )


async def edit_access(db: AsyncSession, user: HRUser, form_id: str) -> tuple[Form, TemplateWorkflow | None]:
    form = await db.get(Form, form_id)
    workflow = await db.get(TemplateWorkflow, form_id)
    if form is None or not manages_template(user, form, workflow):
        raise HTTPException(404, "Template not found.")
    return form, workflow


async def latest_published(db: AsyncSession) -> set[str]:
    versions = (
        select(TemplateWorkflow.family_id, func.max(TemplateWorkflow.version).label("version"))
        .join(Form, Form.id == TemplateWorkflow.form_id)
        .where(Form.status == "approved")
        .group_by(TemplateWorkflow.family_id)
        .subquery()
    )
    return set(await db.scalars(
        select(TemplateWorkflow.form_id).join(
            versions,
            (TemplateWorkflow.family_id == versions.c.family_id)
            & (TemplateWorkflow.version == versions.c.version),
        )
    ))


async def dossier_access(db: AsyncSession, user: HRUser, dossier: Dossier) -> tuple[bool, bool, bool]:
    reviewing = (
        dossier.state != "draft"
        and user.email == dossier.validator_email
        and configured_for(user.email, "validator")
    )
    managing = False
    if dossier.state != "draft" and configured_for(user.email, "hr_manager"):
        form = await db.get(Form, dossier.form_id)
        workflow = await db.get(TemplateWorkflow, dossier.form_id)
        managing = manages_template(user, form, workflow)
    return dossier.requester_id == user.id, reviewing, managing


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


async def notify(db: AsyncSession, dossier: Dossier, recipient: str, subject: str) -> None:
    try:
        await asyncio.to_thread(send_dossier_notification, recipient, dossier.id, subject)
    except (EmailConfigurationError, EmailDeliveryError):
        event(db, dossier, "notification_failed", recipient, subject)
    else:
        event(db, dossier, "notification_sent", recipient, subject)
    await db.commit()


def claim_signature(db: AsyncSession, dossier: Dossier, step: SignatureStep) -> str:
    token = new_invitation_token()
    step.token_hash = hash_invitation_token(token)
    step.expires_at = datetime.now(UTC) + SIGNATURE_LIFETIME
    event(db, dossier, "signature_invitation_created", step.email, str(step.position + 1))
    return token


async def deliver_signature(db: AsyncSession, dossier: Dossier, step: SignatureStep, token: str) -> None:
    try:
        await asyncio.to_thread(send_signature_invitation, step.email, token)
    except (EmailConfigurationError, EmailDeliveryError):
        action = "signature_delivery_failed"
    else:
        action = "signature_invitation_sent"
    event(db, dossier, action, step.email, str(step.position + 1))
    await db.commit()


async def active_signature(db: AsyncSession, credentials: HTTPAuthorizationCredentials | None):
    if credentials is None or len(credentials.credentials) != 43:
        raise HTTPException(404, "Signature link is unavailable.", headers={"Cache-Control": "no-store"})
    step = await db.scalar(select(SignatureStep).where(
        SignatureStep.token_hash == hash_invitation_token(credentials.credentials)
    ))
    if step is None or step.expires_at is None or step.expires_at.replace(tzinfo=UTC) <= datetime.now(UTC):
        raise HTTPException(404, "Signature link is unavailable.", headers={"Cache-Control": "no-store"})
    dossier = await db.get(Dossier, step.dossier_id)
    if dossier.state != "awaiting_signature" or dossier.active_step != step.position or step.decision:
        raise HTTPException(409, "This signature step is closed.", headers={"Cache-Control": "no-store"})
    return dossier, step, verified_snapshot(dossier)


def private(response: Response) -> None:
    response.headers["Cache-Control"] = "no-store"
    response.headers["Referrer-Policy"] = "no-referrer"


def check_pdf(data: bytes) -> None:
    try:
        reader = PdfReader(BytesIO(data), strict=True)
        if reader.is_encrypted or not len(reader.pages):
            raise ValueError("Unreadable PDF")
    except (PyPdfError, ValueError, TypeError, KeyError, IndexError, OSError, RecursionError, OverflowError) as exc:
        raise HTTPException(422, "Upload a readable, unencrypted PDF with at least one page.") from exc


async def attachment_response(db: AsyncSession, dossier: Dossier, attachment_id: str) -> Response:
    attachment = await db.get(DossierAttachment, attachment_id)
    if attachment is None or attachment.dossier_id != dossier.id:
        raise HTTPException(404, "Attachment not found.")
    if dossier.snapshot is not None:
        expected = next((entry["digest"] for entry in verified_snapshot(dossier)["attachments"] if entry["id"] == attachment_id), None)
        if expected != hashlib.sha256(attachment.content).hexdigest():
            raise HTTPException(409, "The frozen attachment could not be verified.")
    response = Response(attachment.content, media_type="application/pdf", headers={
        "Content-Disposition": f"attachment; filename*=UTF-8''{quote(attachment.filename, safe='')}",
        "X-Content-Type-Options": "nosniff",
    })
    private(response)
    return response


router = APIRouter(prefix="/api")

@router.get("/templates")
async def templates(user: HRUser = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    latest = await latest_published(db)
    rows = await db.execute(select(Form, TemplateWorkflow).outerjoin(
        TemplateWorkflow, TemplateWorkflow.form_id == Form.id
    ).order_by(Form.created_at.desc()))
    return [
        {
            "id": form.id, "title": form.title, "status": form.status,
            "version": workflow.version if workflow else None,
            "can_request": form.id in latest,
            "can_edit": manages_template(user, form, workflow),
        }
        for form, workflow in rows
        if form.id in latest or manages_template(user, form, workflow)
    ]

@router.get("/templates/{form_id}")
async def template(form_id: str, user: HRUser = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    form, workflow = await edit_access(db, user, form_id)
    return template_data(form, workflow)

@router.get("/templates/{form_id}/source")
async def download_source(form_id: str, user: HRUser = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    form, _ = await edit_access(db, user, form_id)
    job = await db.get(FormGenerationJob, form.source_job_id) if form.source_job_id else None
    if job is None or not job.document_data:
        raise HTTPException(404, "Source file unavailable.")
    return Response(job.document_data, media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                    headers={"Cache-Control": "no-store", "Content-Disposition": f"attachment; filename*=UTF-8''{quote(job.source_filename, safe='')}"})

@router.put("/templates/{form_id}")
async def save_template(form_id: str, payload: TemplateEdit, user: HRUser = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    form, workflow = await edit_access(db, user, form_id)
    if form.status == "approved":
        family_id = workflow.family_id if workflow else form.id
        if workflow and form.id not in await latest_published(db):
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
    if not workflow.signers or any(
        not signer["role"].strip() or not signer["name"].strip() or not signer["email"]
        for signer in workflow.signers
    ):
        raise HTTPException(422, "Each signature step needs a confirmed role, name and email address.")
    if not form.form_fields or any(not field.get("requirement_confirmed") for field in form.form_fields):
        raise HTTPException(422, "Confirm whether each field is required or optional before publishing.")
    for field in form.form_fields:
        if field["type"] == "table" and not field.get("columns"):
            raise HTTPException(422, f"Add column labels for {field['label']}.")
        if field["type"] in {"select", "radio"} and not field.get("options"):
            raise HTTPException(422, f"Add the available choices for {field['label']}.")
    fields = form.form_fields
    reviewed_workflow = (workflow.validator_email, workflow.signers, workflow.managers, workflow.allow_attachments)
    guard = await db.execute(update(Form).where(
        Form.id == form_id, Form.status == "pending_review", Form.form_fields == fields,
        Form.title == form.title, Form.description == form.description
    ).values(status="approved").execution_options(synchronize_session=False))
    if guard.rowcount != 1:
        raise HTTPException(409, "This draft changed. Reload it before publishing.")
    await db.refresh(workflow)
    if reviewed_workflow != (workflow.validator_email, workflow.signers, workflow.managers, workflow.allow_attachments):
        raise HTTPException(409, "The configured workflow changed. Review it before publishing.")
    await db.refresh(form)
    form.approved_at = datetime.now(UTC)
    await db.commit()
    return template_data(form, workflow)

@router.post("/dossiers", status_code=201)
async def create_dossier(payload: DossierCreate, user: HRUser = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    if payload.form_id not in await latest_published(db):
        raise HTTPException(404, "Published template not found.")
    workflow = await db.get(TemplateWorkflow, payload.form_id)
    dossier = Dossier(form_id=payload.form_id, requester_id=user.id, requester_email=user.email, validator_email=workflow.validator_email)
    db.add(dossier)
    await db.commit()
    return {"id": dossier.id}

@router.get("/dossiers")
async def dossiers(user: HRUser = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    access = [Dossier.requester_id == user.id]
    if configured_for(user.email, "validator"):
        access.append(Dossier.validator_email == user.email)
    if configured_for(user.email, "hr_manager"):
        access.append(Dossier.state != "draft")
    rows = await db.execute(select(Dossier, Form.title).join(Form, Form.id == Dossier.form_id).where(
        or_(*access)
    ).order_by(Dossier.created_at.desc()))
    result = []
    for dossier, title in rows:
        own, reviewing, managing = await dossier_access(db, user, dossier)
        if own or reviewing or managing:
            result.append({"id": dossier.id, "title": title, "state": dossier.state, "assigned_review": reviewing and dossier.state == "awaiting_validation"})
    return result

@router.get("/dossiers/{dossier_id}")
async def read_dossier(dossier_id: str, response: Response, user: HRUser = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    private(response)
    dossier, (own, reviewing, managing) = await get_dossier(db, user, dossier_id)
    form = await db.get(Form, dossier.form_id)
    workflow = await db.get(TemplateWorkflow, dossier.form_id)
    snapshot = verified_snapshot(dossier) if dossier.snapshot else None
    history = await db.scalars(select(DossierEvent).where(DossierEvent.dossier_id == dossier.id).order_by(DossierEvent.id))
    steps = await db.scalars(select(SignatureStep).where(SignatureStep.dossier_id == dossier.id).order_by(SignatureStep.position))
    return {
        "id": dossier.id, "title": form.title, "description": form.description, "fields": form.form_fields,
        "state": dossier.state, "responses": dossier.responses, "version": workflow.version,
        "attachments": await attachments_for(db, dossier.id), "allow_attachments": workflow.allow_attachments,
        "can_edit": own and dossier.state == "draft",
        "can_review": reviewing and dossier.state == "awaiting_validation",
        "can_resend": (reviewing or managing) and dossier.state in {"awaiting_validation", "awaiting_signature"},
        "can_cancel": managing and dossier.state in {"awaiting_validation", "awaiting_signature"},
        "digest": dossier.digest, "snapshot": snapshot,
        "active_step": dossier.active_step,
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
    attachment = await db.get(DossierAttachment, attachment_id)
    if attachment is None or attachment.dossier_id != dossier.id:
        raise HTTPException(404, "Attachment not found.")
    await change_dossier(db, dossier)
    await db.delete(attachment)
    await db.commit()

@router.get("/dossiers/{dossier_id}/attachments/{attachment_id}")
async def download_attachment(dossier_id: str, attachment_id: str, user: HRUser = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    dossier, _ = await get_dossier(db, user, dossier_id)
    return await attachment_response(db, dossier, attachment_id)

@router.post("/dossiers/{dossier_id}/submit")
async def submit_dossier(dossier_id: str, payload: SubmissionCreate | None = None, user: HRUser = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    dossier, (own, _, _) = await get_dossier(db, user, dossier_id)
    if not own or dossier.state != "draft":
        raise HTTPException(403, "Only the requester can submit a draft.")
    if not configured_for(dossier.validator_email, "validator"):
        raise HTTPException(409, "The assigned validator is unavailable. Contact HR.")
    form = await db.get(Form, dossier.form_id)
    responses = payload.responses if payload is not None else dossier.responses
    validate_submission(form, responses, await attachments_for(db, dossier.id))
    await change_dossier(db, dossier, responses=responses, state="awaiting_validation")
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
    if payload.action == "refuse":
        await change_dossier(db, dossier, state="validation_refused")
        event(db, dossier, "validation_refused", user.email)
        await db.commit()
        await notify(db, dossier, dossier.requester_email, "Dossier validation refused")
        return {"state": dossier.state}
    form = await db.get(Form, dossier.form_id)
    workflow = await db.get(TemplateWorkflow, dossier.form_id)
    snapshot = {
        "title": form.title, "description": form.description, "version": workflow.version,
        "fields": form.form_fields, "responses": dossier.responses, "attachments": await attachments_for(db, dossier.id),
        "signers": workflow.signers, "validated_by": user.email,
    }
    await change_dossier(db, dossier, snapshot=snapshot, digest=fingerprint(snapshot), state="awaiting_signature", active_step=0)
    steps = [SignatureStep(dossier_id=dossier.id, position=index, role=signer["role"], name=signer["name"], email=signer["email"]) for index, signer in enumerate(workflow.signers)]
    db.add_all(steps)
    event(db, dossier, "validated", user.email)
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
    steps = list(await db.scalars(select(SignatureStep).where(
        SignatureStep.dossier_id == dossier.id
    ).order_by(SignatureStep.position)))
    from app.dossier_pdf import make_pdf
    data = await asyncio.to_thread(make_pdf, snapshot, steps, dossier.digest)
    response = Response(data, media_type="application/pdf", headers={
        "Content-Disposition": 'attachment; filename="dossier.pdf"',
        "X-Content-Type-Options": "nosniff",
    })
    private(response)
    return response

@router.get("/public/signature")
async def view_signature(response: Response, credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme), db: AsyncSession = Depends(get_db)):
    private(response)
    _, step, snapshot = await active_signature(db, credentials)
    return {key: snapshot[key] for key in ("title", "description", "fields", "responses", "attachments")} | {
        "name": step.name, "role": step.role,
    }

@router.get("/public/signature/attachments/{attachment_id}")
async def signer_attachment(attachment_id: str, credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme), db: AsyncSession = Depends(get_db)):
    dossier, _, _ = await active_signature(db, credentials)
    return await attachment_response(db, dossier, attachment_id)

@router.post("/public/signature")
async def decide_signature(payload: SignatureDecision, response: Response, credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme), db: AsyncSession = Depends(get_db)):
    private(response)
    dossier, step, _ = await active_signature(db, credentials)
    next_step = await db.get(SignatureStep, (dossier.id, step.position + 1)) if payload.action == "sign" else None
    state = "awaiting_signature" if next_step else "completed" if payload.action == "sign" else "signature_refused"
    active_token = select(SignatureStep.dossier_id).where(
        SignatureStep.dossier_id == dossier.id,
        SignatureStep.position == step.position,
        SignatureStep.token_hash == hash_invitation_token(credentials.credentials),
        SignatureStep.expires_at > datetime.now(UTC),
    ).exists()
    await change_dossier(
        db, dossier, guard=active_token, state=state,
        active_step=next_step.position if next_step else None,
    )
    step.decision = payload.action
    step.decided_at = datetime.now(UTC)
    step.token_hash = None
    detail = str(step.position + 1)
    if payload.action == "refuse" and payload.reason.strip():
        detail += f" · {payload.reason.strip()}"
    event(db, dossier, "signed" if payload.action == "sign" else "signature_refused", step.email, detail)
    token = claim_signature(db, dossier, next_step) if next_step else None
    await db.commit()
    if next_step:
        await deliver_signature(db, dossier, next_step, token)
    else:
        await notify(db, dossier, dossier.requester_email, "Dossier fully signed" if state == "completed" else "Dossier signature refused")
    return {"state": state}
