import asyncio
import hmac
import json
import logging
import os
import uuid
import zlib
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from io import BytesIO
from typing import Any
from xml.etree import ElementTree
from zipfile import BadZipFile, ZipFile

import httpx
from fastapi import (
    Depends,
    FastAPI,
    File,
    Form as FormParam,
    HTTPException,
    Query,
    Response,
    UploadFile,
    WebSocket,
    WebSocketDisconnect,
    status,
)
from fastapi.security import HTTPAuthorizationCredentials
from pydantic import ValidationError
from sqlalchemy import inspect, or_, select, text, update
from sqlalchemy.engine import Connection
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased, defer

from app.accounts import router as accounts_router
from app.database import Base, SessionLocal, engine, get_db
from app.form_storage import (
    create_form_response_table,
    default_form_storage_schema,
    form_response_table,
    form_response_values,
    migrate_form_response_tables,
    persist_form_response,
    submission_filter_expression,
    validate_form_storage_schema,
)
from app.form_visibility import form_entry_fields, visible_form_fields
from app.models import (
    Form,
    FormGenerationJob,
    FormInvitation,
    FormSubmission,
    HRUser,
    Respondent,
    SubmissionReview,
    as_utc,
    new_id,
)
from app.reviews import notify_reviewer, router as review_router
from app.signatures import normalize_signature_png
from app.schemas import (
    EmailInvitationCreate,
    EmailInvitationRead,
    FormDraftUpdate,
    FormGenerationJobRead,
    GeneratedForms,
    InvitationCodeVerify,
    InvitationSessionRead,
    InvitedResponseCompletion,
    InvitedResponseDraft,
    InvitedResponseReceipt,
    MySubmissionRead,
    PublishedFormRead,
    PublishedFormSummary,
    PublicFormField,
    PublicFormRead,
    PublicInvitationRead,
    FormRead,
    FormStorageSchema,
    RespondentProfileCreate,
    SubmissionFilter,
    SubmissionCreate,
    SubmissionRead,
    SubmissionStatusRead,
    UserRead,
)
from app.security import (
    bearer_scheme,
    get_clerk_hr_user,
    get_current_user,
    is_admin,
    require_admin,
    require_forms_access,
    require_workspace_access,
    workspace_user_read,
)
from app.invitations import (
    EmailConfigurationError,
    EmailDeliveryError,
    hash_invitation_draft,
    hash_invitation_token,
    hash_verification_code,
    new_invitation_token,
    new_verification_code,
    send_form_invitation,
    send_verification_code,
)

MAX_FILE_SIZE = 20 * 1024 * 1024
AI_SERVICE_URL = os.getenv("AI_SERVICE_URL", "http://ai-service:8001").rstrip("/")
STORAGE_AI_SERVICE_URL = os.getenv(
    "STORAGE_AI_SERVICE_URL", "http://storage-ai-service:8002"
).rstrip("/")
DOCX_CONTENT_TYPES_FILE = "[Content_Types].xml"
DOCX_MAIN_PART = "word/document.xml"
DOCX_MAIN_CONTENT_TYPE = (
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"
)
MAX_DOCX_CONTENT_TYPES_SIZE = 1024 * 1024
GENERATION_POLL_INTERVAL = 0.5
GENERATION_PROGRESS_LIMIT = 20
INVITATION_CODE_LIFETIME = timedelta(minutes=10)
INVITATION_SESSION_LIFETIME = timedelta(minutes=30)
INVITATION_CODE_RESEND_DELAY = timedelta(seconds=60)
MAX_INVITATION_CODE_ATTEMPTS = 5
logger = logging.getLogger(__name__)
generation_semaphore = asyncio.Semaphore(1)


def migrate_sqlite_schema(connection: Connection) -> None:
    inspector = inspect(connection)
    if "forms" in inspector.get_table_names():
        columns = {column["name"] for column in inspector.get_columns("forms")}
        if "storage_schema" not in columns:
            connection.execute(text("ALTER TABLE forms ADD COLUMN storage_schema JSON"))
        for column, sql_type in (
            ("version", "INTEGER NOT NULL DEFAULT 1"),
            ("draft_revision", "INTEGER NOT NULL DEFAULT 0"),
            ("previous_version_id", "VARCHAR(36) REFERENCES forms(id)"),
            ("reviewer_email", "VARCHAR(320)"),
        ):
            if column not in columns:
                connection.execute(text(f"ALTER TABLE forms ADD COLUMN {column} {sql_type}"))
        connection.execute(
            text(
                "CREATE UNIQUE INDEX IF NOT EXISTS ix_forms_previous_version_id "
                "ON forms (previous_version_id)"
            )
        )

    if "hr_users" in inspector.get_table_names():
        columns = {column["name"] for column in inspector.get_columns("hr_users")}
        for column, sql_type in (
            ("clerk_user_id", "VARCHAR(255)"),
            ("role", "VARCHAR(16) NOT NULL DEFAULT 'hr'"),
            ("access_status", "VARCHAR(16) NOT NULL DEFAULT 'pending'"),
            ("access_decided_at", "DATETIME"),
            ("access_decided_by_id", "VARCHAR(36) REFERENCES hr_users(id)"),
        ):
            if column not in columns:
                connection.execute(text(f"ALTER TABLE hr_users ADD COLUMN {column} {sql_type}"))
        connection.execute(
            text(
                "CREATE UNIQUE INDEX IF NOT EXISTS ix_hr_users_clerk_user_id "
                "ON hr_users (clerk_user_id)"
            )
        )

    if "form_generation_jobs" in inspector.get_table_names():
        columns = {
            column["name"] for column in inspector.get_columns("form_generation_jobs")
        }
        if "model_id" not in columns:
            connection.execute(
                text("ALTER TABLE form_generation_jobs ADD COLUMN model_id VARCHAR(255)")
            )
        if "document_data" not in columns:
            connection.execute(
                text("ALTER TABLE form_generation_jobs ADD COLUMN document_data BLOB")
            )
        if "form_ids" not in columns:
            connection.execute(text("ALTER TABLE form_generation_jobs ADD COLUMN form_ids JSON"))
        if "progress_steps" not in columns:
            connection.execute(text("ALTER TABLE form_generation_jobs ADD COLUMN progress_steps JSON"))

    if "form_submissions" in inspector.get_table_names():
        columns = {
            column["name"] for column in inspector.get_columns("form_submissions")
        }
        if "invitation_id" not in columns:
            connection.execute(
                text("ALTER TABLE form_submissions ADD COLUMN invitation_id VARCHAR(36)")
            )
        for column, sql_type in (
            ("respondent_email", "VARCHAR(320)"),
            ("respondent_first_name", "VARCHAR(100)"),
            ("respondent_last_name", "VARCHAR(100)"),
            ("respondent_phone", "VARCHAR(40)"),
            ("signature_image", "BLOB"),
            ("respondent_user_id", "VARCHAR(36) REFERENCES hr_users(id)"),
        ):
            if column not in columns:
                connection.execute(
                    text(f"ALTER TABLE form_submissions ADD COLUMN {column} {sql_type}")
                )
        connection.execute(
            text(
                "CREATE UNIQUE INDEX IF NOT EXISTS ix_form_submissions_invitation_id "
                "ON form_submissions (invitation_id)"
            )
        )

    if "form_invitations" in inspector.get_table_names():
        columns = {column["name"] for column in inspector.get_columns("form_invitations")}
        for column, sql_type in (
            ("invited_by_id", "VARCHAR(36) REFERENCES hr_users(id)"),
            ("reviewer_email", "VARCHAR(320)"),
            ("draft_hash", "VARCHAR(64)"),
        ):
            if column not in columns:
                connection.execute(text(f"ALTER TABLE form_invitations ADD COLUMN {column} {sql_type}"))

    if "submission_reviews" in inspector.get_table_names():
        columns = {column["name"] for column in inspector.get_columns("submission_reviews")}
        for column, sql_type in (
            ("hr_status", "VARCHAR(24) NOT NULL DEFAULT 'pending'"),
            ("af_status", "VARCHAR(24)"),
            ("hr_decided_at", "DATETIME"),
            ("af_decided_at", "DATETIME"),
            ("af_decided_by_id", "VARCHAR(36) REFERENCES hr_users(id) ON DELETE SET NULL"),
        ):
            if column not in columns:
                connection.execute(text(f"ALTER TABLE submission_reviews ADD COLUMN {column} {sql_type}"))
        if "hr_status" not in columns:
            connection.execute(text("""
                UPDATE submission_reviews
                SET hr_status = status, hr_decided_at = decided_at,
                    af_status = CASE WHEN status = 'pending' THEN 'pending' END
            """))


@asynccontextmanager
async def lifespan(application: FastAPI):
    async with SessionLocal.begin() as db:
        connection = await db.connection()
        if connection.dialect.name == "sqlite":
            # Start a write transaction before inspecting or changing the schema.
            await connection.exec_driver_sql("BEGIN IMMEDIATE")
        await connection.run_sync(Base.metadata.create_all)
        if connection.dialect.name == "sqlite":
            await connection.run_sync(migrate_sqlite_schema)
            await connection.execute(
                update(FormGenerationJob)
                .where(
                    FormGenerationJob.status == "processing",
                    FormGenerationJob.document_data.is_not(None),
                )
                .values(status="queued", progress_steps=None)
            )
            await connection.execute(
                update(FormGenerationJob)
                .where(
                    FormGenerationJob.status.in_({"queued", "processing"}),
                    FormGenerationJob.document_data.is_(None),
                )
                .values(
                    status="failed",
                    error="The source document is unavailable. Please upload it again.",
                )
            )
        await migrate_form_response_tables(db)
    worker_task = asyncio.create_task(generation_worker())
    try:
        yield
    finally:
        try:
            worker_task.cancel()
            await asyncio.gather(worker_task, return_exceptions=True)
        finally:
            await engine.dispose()

app = FastAPI(title="RH Flow API", version="0.1.0", lifespan=lifespan)
app.include_router(review_router)
app.include_router(accounts_router)

class ConnectionManager:
    def __init__(self) -> None:
        self.connections: dict[str, set[WebSocket]] = {}

    async def connect(self, user_id: str, websocket: WebSocket) -> None:
        await websocket.accept()
        self.connections.setdefault(user_id, set()).add(websocket)

    def disconnect(self, user_id: str, websocket: WebSocket) -> None:
        sockets = self.connections.get(user_id)
        if sockets is None:
            return
        sockets.discard(websocket)
        if not sockets:
            self.connections.pop(user_id, None)

    async def notify(self, user_id: str, payload: dict[str, object]) -> None:
        for websocket in list(self.connections.get(user_id, set())):
            try:
                await websocket.send_json(payload)
            except (WebSocketDisconnect, RuntimeError, OSError):
                logger.debug("Removing a disconnected form-generation WebSocket.")
                self.disconnect(user_id, websocket)


websocket_manager = ConnectionManager()


def draft_fields(form: Form) -> list[dict[str, Any]]:
    return [
        field if field.get("required_status") is not None
        else {**field, "required_status": "undetermined", "required": False}
        for field in form_entry_fields(form.title, form.form_fields)
    ]


def published_form_url(form: Form) -> str:
    return f"/validforms/{form.id}"


def as_form_read(form: Form, next_version: Form | None = None) -> FormRead:
    superseded = next_version is not None and next_version.status == "approved"
    return FormRead(
        id=form.id,
        title=form.title,
        description=form.description,
        fields=draft_fields(form) if form.status == "pending_review" else form_entry_fields(form.title, form.form_fields),
        status=form.status,
        created_at=form.created_at,
        approved_at=form.approved_at,
        storage_schema=form.storage_schema,
        published_url=published_form_url(form) if form.status == "approved" else None,
        submission_url=(
            app.url_path_for("submit_as_hr", form_id=form.id)
            if form.status == "approved" and not superseded else None
        ),
        version=form.version,
        draft_revision=form.draft_revision,
        previous_version_id=form.previous_version_id,
        next_version_id=next_version.id if next_version is not None else None,
        superseded=superseded,
        reviewer_email=form.reviewer_email,
    )


def as_generation_job_read(job: FormGenerationJob) -> FormGenerationJobRead:
    return FormGenerationJobRead(
        id=job.id,
        source_filename=job.source_filename,
        status=job.status,
        progress_steps=job.progress_steps or [],
        form_id=job.form_id,
        form_ids=job.form_ids or ([job.form_id] if job.form_id else []),
        error=job.error,
        created_at=job.created_at,
        updated_at=job.updated_at,
    )


async def get_owned_form(form_id: str, user: HRUser, db: AsyncSession) -> Form:
    form = await db.get(Form, form_id)
    if form is None or form.owner_id != user.id:
        raise HTTPException(status_code=404, detail="Form not found.")
    return form


async def get_next_version(form: Form, db: AsyncSession) -> Form | None:
    return await db.scalar(
        select(Form).where(Form.previous_version_id == form.id, Form.owner_id == form.owner_id)
    )


async def require_current_form(form: Form, db: AsyncSession) -> None:
    # Serialize new dossiers with publication, while existing invitations keep their version.
    await db.execute(
        update(Form).where(Form.id == form.id).values(status=Form.status)
        .execution_options(synchronize_session=False)
    )
    next_version = await get_next_version(form, db)
    if next_version is not None and next_version.status == "approved":
        raise HTTPException(
            status_code=409, detail="A newer version is published. Open it to start a new response."
        )


def validate_submission(form: Form, responses: dict[str, Any], *, verified_draft: bool = False) -> None:
    entry_fields = form_entry_fields(form.title, form.form_fields)
    allowed_names = {field["name"] for field in entry_fields}
    unknown_names = set(responses) - allowed_names
    if unknown_names:
        raise HTTPException(
            status_code=422,
            detail=f"Unknown form fields: {', '.join(sorted(unknown_names))}.",
        )

    form_fields = visible_form_fields(entry_fields, responses)
    inactive_names = set(responses) - {field["name"] for field in form_fields}
    if inactive_names:
        if not verified_draft or entry_fields is form.form_fields:
            raise HTTPException(status_code=422, detail="Submit only fields that apply to the selected choices.")
        # A verification code already issued for the original layout authenticates its full response.
        form_fields = form.form_fields

    missing = [
        field["label"]
        for field in form_fields
        if field.get("required")
        and (
            field["name"] not in responses
            or responses[field["name"]] is None
            or (isinstance(responses[field["name"]], str) and not responses[field["name"]].strip())
            or responses[field["name"]] == []
            or responses[field["name"]] is False
        )
    ]
    if missing:
        raise HTTPException(
            status_code=422,
            detail=f"Please answer required fields: {', '.join(missing)}.",
        )
    if form.storage_schema is not None:
        storage_schema = FormStorageSchema.model_validate(form.storage_schema)
        try:
            form_response_values(form, storage_schema, responses)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc


async def generate_form_storage_schema(form: Form) -> FormStorageSchema:
    payload = {
        "form": {
            "title": form.title,
            "description": form.description,
            "fields": [PublicFormField.model_validate(field).model_dump(exclude={"visible_when"}) for field in form.form_fields],
        }
    }
    try:
        async with httpx.AsyncClient(timeout=12.0) as client:
            response = await client.post(
                f"{STORAGE_AI_SERVICE_URL}/api/forms/schema/generate",
                json=payload,
            )
        response.raise_for_status()
        storage_schema = FormStorageSchema.model_validate(response.json())
        validate_form_storage_schema(form.form_fields, storage_schema)
    except (httpx.HTTPError, ValueError) as exc:
        logger.warning(
            "Using default storage schema for form %s after %s.", form.id, type(exc).__name__
        )
        return default_form_storage_schema(form.form_fields)
    return storage_schema


def is_valid_docx(document: bytes) -> bool:
    try:
        with ZipFile(BytesIO(document)) as package:
            content_types_info = package.getinfo(DOCX_CONTENT_TYPES_FILE)
            package.getinfo(DOCX_MAIN_PART)
            if content_types_info.file_size > MAX_DOCX_CONTENT_TYPES_SIZE:
                return False
            content_types = ElementTree.fromstring(package.read(content_types_info))
    except (
        BadZipFile,
        EOFError,
        KeyError,
        ElementTree.ParseError,
        OSError,
        RuntimeError,
        zlib.error,
    ):
        return False

    return any(
        part.attrib.get("PartName") == f"/{DOCX_MAIN_PART}"
        and part.attrib.get("ContentType") == DOCX_MAIN_CONTENT_TYPE
        for part in content_types
    )


async def fail_generation_job(job_id: str, message: str) -> None:
    async with SessionLocal() as db:
        job = await db.get(FormGenerationJob, job_id)
        if job is None:
            logger.error("Cannot fail missing form-generation job %s.", job_id)
            return
        if job.status in {"completed", "failed"}:
            return
        job.status = "failed"
        job.error = message[:1000]
        job.document_data = None
        await db.commit()
        await db.refresh(job)
    await websocket_manager.notify(
        job.owner_id,
        {
            "type": "job_update",
            "job": as_generation_job_read(job).model_dump(mode="json"),
        },
    )


async def record_generation_progress(db: AsyncSession, job: FormGenerationJob, message: str) -> None:
    steps = [*(job.progress_steps or []), message]
    job.progress_steps = steps[-GENERATION_PROGRESS_LIMIT:]
    await db.commit()
    await db.refresh(job, ["updated_at"])
    await websocket_manager.notify(
        job.owner_id,
        {
            "type": "progress",
            "job_id": job.id,
            "message": message,
            "job": as_generation_job_read(job).model_dump(mode="json"),
        },
    )


async def handle_generation_stream_event(
    job_id: str,
    event_type: str,
    payload: dict[str, object],
) -> bool:
    if event_type not in {"result", "error", "progress", "diagnostic"}:
        return False

    async with SessionLocal() as db:
        job = await db.get(FormGenerationJob, job_id, options=[defer(FormGenerationJob.document_data)])
        if job is None:
            raise RuntimeError(f"Form-generation job {job_id} no longer exists.")
        if job.status in {"completed", "failed"}:
            return True

        if event_type == "result":
            # Accept a single-form result from an AI service running the previous version.
            batch = {"forms": [payload]} if "forms" not in payload else payload
            try:
                generated_forms = GeneratedForms.model_validate(batch).forms
            except ValidationError as exc:
                raise RuntimeError("The AI service returned invalid form drafts.") from exc
            await record_generation_progress(db, job, "Saving drafts for review.")
            forms = [
                Form(
                    id=new_id(),
                    owner_id=job.owner_id,
                    title=generated.title,
                    description=generated.description,
                    form_fields=[field.model_dump() for field in generated.fields],
                    status="pending_review",
                )
                for generated in generated_forms
            ]
            schemas = await asyncio.gather(*(generate_form_storage_schema(form) for form in forms))
            for form, schema in zip(forms, schemas, strict=True):
                form.storage_schema = schema.model_dump(mode="json")
            db.add_all(forms)
            await db.flush()
            job.status = "completed"
            job.form_id = forms[0].id
            job.form_ids = [form.id for form in forms]
            job.error = None
            job.document_data = None
            await db.commit()
            await db.refresh(job)
            notification = {
                "type": "job_update",
                "job": as_generation_job_read(job).model_dump(mode="json"),
                "form": as_form_read(forms[0]).model_dump(mode="json"),
                "forms": [{"id": form.id, "title": form.title} for form in forms],
            }
            await websocket_manager.notify(job.owner_id, notification)
            return True

        if event_type == "error":
            message = payload.get("message")
            failure = message if isinstance(message, str) else "Form generation failed."
            job.status = "failed"
            job.error = failure[:1000]
            job.document_data = None
            await db.commit()
            await db.refresh(job)
            notification = {
                "type": "job_update",
                "job": as_generation_job_read(job).model_dump(mode="json"),
            }
            await websocket_manager.notify(job.owner_id, notification)
            return True

        if event_type == "diagnostic":
            await websocket_manager.notify(job.owner_id, {"type": "diagnostic", "job_id": job.id, "data": payload})
        else:
            message = payload.get("message")
            if isinstance(message, str) and message.strip():
                await record_generation_progress(db, job, message.strip()[:200])
        return False


async def process_generation_job(
    job_id: str,
    filename: str,
    document: bytes,
    model: str | None,
) -> None:
    try:
        async with generation_semaphore:
            async with SessionLocal() as db:
                job = await db.get(FormGenerationJob, job_id)
                if job is None:
                    logger.error("Cannot process missing form-generation job %s.", job_id)
                    return
                job.status = "processing"
                job.progress_steps = ["Reading the DOCX."]
                await db.commit()
                await db.refresh(job)
                owner_id = job.owner_id
            await websocket_manager.notify(
                owner_id,
                {
                    "type": "job_update",
                    "job": as_generation_job_read(job).model_dump(mode="json"),
                },
            )

            data = {"model": model} if model is not None else {}
            timeout = httpx.Timeout(300.0, connect=20.0)
            async with httpx.AsyncClient(timeout=timeout) as client:
                async with client.stream(
                    "POST",
                    f"{AI_SERVICE_URL}/api/forms/generate/stream",
                    headers={"X-Generation-Job-ID": job_id},
                    files={"file": (filename, document)},
                    data=data,
                ) as response:
                    if not response.is_success:
                        body = await response.aread()
                        try:
                            details = json.loads(body).get("detail")
                        except (json.JSONDecodeError, AttributeError):
                            details = None
                        error = details if isinstance(details, str) else "The AI service could not generate the form."
                        raise RuntimeError(error)

                    event_type = ""
                    data_lines: list[str] = []
                    terminal_event_seen = False
                    async for line in response.aiter_lines():
                        if line.startswith("event:"):
                            event_type = line[6:].strip()
                        elif line.startswith("data:"):
                            data_lines.append(line[5:].lstrip())
                        elif not line and event_type and data_lines:
                            payload = json.loads("\n".join(data_lines))
                            if not isinstance(payload, dict):
                                raise ValueError("The AI service returned an invalid stream event.")
                            terminal_event_seen = await handle_generation_stream_event(
                                job_id,
                                event_type,
                                payload,
                            )
                            event_type = ""
                            data_lines.clear()
                            if terminal_event_seen:
                                break
                    if not terminal_event_seen and event_type and data_lines:
                        payload = json.loads("\n".join(data_lines))
                        if not isinstance(payload, dict):
                            raise ValueError("The AI service returned an invalid stream event.")
                        terminal_event_seen = await handle_generation_stream_event(
                            job_id,
                            event_type,
                            payload,
                        )
                    if not terminal_event_seen:
                        raise RuntimeError("The AI service ended before generation completed.")
    except httpx.TimeoutException:
        logger.exception("Timed out while generating form for job %s.", job_id)
        await fail_generation_job(job_id, "Timed out while generating the form. Please try again.")
    except httpx.RequestError:
        logger.exception("Could not reach the AI service for job %s.", job_id)
        await fail_generation_job(job_id, "Could not reach the AI service. Please try again.")
    except RuntimeError as exc:
        logger.error("Form-generation job %s failed: %s", job_id, exc)
        await fail_generation_job(job_id, str(exc))
    except Exception:
        logger.exception("Form-generation job %s failed.", job_id)
        await fail_generation_job(job_id, "Form generation failed. Please try again.")


async def generation_worker() -> None:
    while True:
        async with SessionLocal() as db:
            job = await db.scalar(
                select(FormGenerationJob)
                .where(FormGenerationJob.status == "queued")
                .order_by(FormGenerationJob.created_at)
                .limit(1)
            )
            if job is not None:
                document = job.document_data
                filename = job.source_filename
                model = job.model_id
                job_id = job.id
                if document is None:
                    job.status = "failed"
                    job.error = "The source document is unavailable. Please upload it again."
                    await db.commit()
                    continue
                job.status = "processing"
                await db.commit()
            else:
                document = None

        if job is None:
            await asyncio.sleep(GENERATION_POLL_INTERVAL)
            continue
        if document is not None:
            await process_generation_job(job_id, filename, document, model)


@app.get("/health")
@app.get("/api/health")
async def health_check() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/api/auth/me", response_model=UserRead)
async def current_user(user: HRUser = Depends(get_current_user)) -> UserRead:
    return workspace_user_read(user)














@app.get("/api/ai/models")
async def list_ai_models(
    _user: HRUser = Depends(require_admin),
) -> dict[str, object]:
    try:
        async with httpx.AsyncClient(timeout=20.0) as client:
            response = await client.get(f"{AI_SERVICE_URL}/api/models")
            response.raise_for_status()
    except httpx.TimeoutException as exc:
        raise HTTPException(status_code=504, detail="Timed out while loading generation models.") from exc
    except httpx.RequestError as exc:
        raise HTTPException(status_code=502, detail="Could not reach the AI service.") from exc
    except httpx.HTTPStatusError as exc:
        raise HTTPException(status_code=502, detail="The AI service could not list generation models.") from exc

    try:
        result = response.json()
    except ValueError as exc:
        raise HTTPException(status_code=502, detail="AI service returned an invalid model list.") from exc
    if (
        not isinstance(result, dict)
        or not isinstance(result.get("models"), list)
        or any(not isinstance(model, str) or not model for model in result["models"])
        or not isinstance(result.get("default_model"), str)
    ):
        raise HTTPException(status_code=502, detail="AI service returned an invalid model list.")
    return {"models": result["models"], "default_model": result["default_model"]}


@app.post(
    "/api/forms/generate",
    response_model=FormGenerationJobRead,
    status_code=status.HTTP_202_ACCEPTED,
)
async def enqueue_form_generation(
    file: UploadFile = File(...),
    model: str | None = FormParam(default=None, max_length=255),
    user: HRUser = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> FormGenerationJobRead:
    filename = (file.filename or "").replace("\\", "/").rsplit("/", 1)[-1]
    if not filename.lower().endswith(".docx"):
        raise HTTPException(status_code=415, detail="Upload a .docx document.")

    document = await file.read(MAX_FILE_SIZE + 1)
    if len(document) > MAX_FILE_SIZE:
        raise HTTPException(status_code=413, detail="DOCX files must be 20 MB or smaller.")
    if not is_valid_docx(document):
        raise HTTPException(status_code=415, detail="Upload a valid .docx document.")
    model_id = model.strip() if model is not None else None
    if model is not None and not model_id:
        raise HTTPException(status_code=422, detail="Select a generation model.")

    job_id = str(uuid.uuid4())
    job = FormGenerationJob(
        id=job_id,
        owner_id=user.id,
        source_filename=filename[:255],
        model_id=model_id,
        document_data=document,
        status="queued",
    )
    db.add(job)
    try:
        await db.commit()
        await db.refresh(job)
    except Exception:
        await db.rollback()
        raise

    return as_generation_job_read(job)


@app.get("/api/form-generation-jobs", response_model=list[FormGenerationJobRead])
async def list_generation_jobs(
    user: HRUser = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> list[FormGenerationJobRead]:
    jobs = await db.scalars(
        select(FormGenerationJob)
        .where(FormGenerationJob.owner_id == user.id)
        .order_by(FormGenerationJob.created_at.desc())
    )
    return [as_generation_job_read(job) for job in jobs]


@app.get("/api/form-generation-jobs/{job_id}", response_model=FormGenerationJobRead)
async def read_generation_job(
    job_id: str,
    user: HRUser = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> FormGenerationJobRead:
    job = await db.get(FormGenerationJob, job_id, options=[defer(FormGenerationJob.document_data)])
    if job is None or job.owner_id != user.id:
        raise HTTPException(status_code=404, detail="Generation job not found.")
    return as_generation_job_read(job)


@app.websocket("/api/ws/form-generation")
async def form_generation_notifications(websocket: WebSocket) -> None:
    token = websocket.query_params.get("token")
    if not token:
        await websocket.close(code=4401)
        return
    async with SessionLocal() as db:
        try:
            user = await get_clerk_hr_user(token, db)
        except HTTPException as exc:
            await websocket.close(code=4401 if exc.status_code in {401, 403, 409} else 1011)
            return
        if not is_admin(user):
            await websocket.close(code=4403)
            return

    await websocket_manager.connect(user.id, websocket)
    try:
        while True:
            await websocket.receive_text()
    except WebSocketDisconnect:
        websocket_manager.disconnect(user.id, websocket)


@app.get("/api/forms", response_model=list[FormRead])
async def list_forms(
    user: HRUser = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> list[FormRead]:
    successor = aliased(Form)
    versions = await db.execute(
        select(Form, successor)
        .outerjoin(
            successor,
            (successor.previous_version_id == Form.id) & (successor.owner_id == Form.owner_id),
        )
        .where(Form.owner_id == user.id)
        .order_by(Form.created_at.desc())
    )
    return [as_form_read(form, next_version) for form, next_version in versions]


@app.get("/api/validforms", response_model=list[PublishedFormSummary])
async def list_published_forms(
    _user: HRUser = Depends(require_forms_access),
    db: AsyncSession = Depends(get_db),
) -> list[PublishedFormSummary]:
    successor = aliased(Form)
    superseded = select(successor.id).where(
        successor.previous_version_id == Form.id, successor.status == "approved"
    ).exists()
    forms = await db.scalars(
        select(Form)
        .where(Form.status == "approved", ~superseded)
        .order_by(Form.approved_at.desc(), Form.created_at.desc())
    )
    return [
        PublishedFormSummary(id=form.id, title=form.title, version=form.version, url=published_form_url(form))
        for form in forms
        if form.storage_schema is not None
    ]


@app.get("/api/validforms/{form_id}", response_model=PublishedFormRead)
async def read_published_form(
    form_id: str,
    _user: HRUser = Depends(require_forms_access),
    db: AsyncSession = Depends(get_db),
) -> PublishedFormRead:
    form = await db.get(Form, form_id)
    if form is None or form.status != "approved" or form.storage_schema is None:
        raise HTTPException(status_code=404, detail="Published form not found.")
    while (successor := await get_next_version(form, db)) is not None and successor.status == "approved":
        form = successor
    return PublishedFormRead(
        title=form.title,
        description=form.description,
        version=form.version,
        fields=form_entry_fields(form.title, form.form_fields),
        submission_url=app.url_path_for("submit_as_hr", form_id=form.id),
        invitations_url=app.url_path_for("create_form_email_invitation", form_id=form.id),
    )


@app.get("/api/my-submissions", response_model=list[MySubmissionRead])
async def list_my_submissions(
    user: HRUser = Depends(require_workspace_access),
    db: AsyncSession = Depends(get_db),
) -> list[MySubmissionRead]:
    rows = await db.execute(
        select(FormSubmission, Form, SubmissionReview)
        .join(Form, Form.id == FormSubmission.form_id)
        .outerjoin(SubmissionReview, SubmissionReview.submission_id == FormSubmission.id)
        .where(
            FormSubmission.respondent_type == "hr",
            (FormSubmission.respondent_user_id == user.id) | (
                FormSubmission.respondent_user_id.is_(None)
                & (FormSubmission.respondent_email == user.email)
            ),
        )
        .order_by(FormSubmission.submitted_at.desc())
    )
    return [
        MySubmissionRead(
            id=submission.id,
            form_title=form.title,
            form_version=form.version,
            submitted_at=submission.submitted_at,
            review=review,
        )
        for submission, form, review in rows
    ]














@app.get("/api/forms/{form_id}", response_model=FormRead)
async def read_form(
    form_id: str,
    user: HRUser = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> FormRead:
    form = await get_owned_form(form_id, user, db)
    return as_form_read(form, await get_next_version(form, db))


@app.post("/api/forms/{form_id}/revisions", response_model=FormRead)
async def revise_form(
    form_id: str,
    user: HRUser = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> FormRead:
    form = await get_owned_form(form_id, user, db)
    if form.status != "approved":
        raise HTTPException(status_code=409, detail="Publish this draft before creating a new version.")
    existing = await get_next_version(form, db)
    if existing is None:
        fields = [
            {
                **field,
                "required_status": field.get("required_status") or (
                    "required" if field.get("required") else "optional"
                ),
            }
            for field in form_entry_fields(form.title, form.form_fields)
        ]
        draft = Form(
            owner_id=user.id,
            title=form.title,
            description=form.description,
            form_fields=fields,
            storage_schema=form.storage_schema,
            reviewer_email=form.reviewer_email,
            version=form.version + 1,
            previous_version_id=form.id,
        )
        previous_id, owner_id = form.id, user.id
        db.add(draft)
        try:
            await db.commit()
        except IntegrityError:
            await db.rollback()
            existing = await db.scalar(
                select(Form).where(Form.previous_version_id == previous_id, Form.owner_id == owner_id)
            )
            if existing is None:
                raise
        else:
            await db.refresh(draft)
            return as_form_read(draft)
    if existing.status != "pending_review":
        raise HTTPException(status_code=409, detail="Create revisions from the latest published version.")
    return as_form_read(existing)


@app.put("/api/forms/{form_id}/draft", response_model=FormRead)
async def update_form_draft(
    form_id: str,
    payload: FormDraftUpdate,
    user: HRUser = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> FormRead:
    form = await get_owned_form(form_id, user, db)
    previous_fields = {field["name"]: field for field in form.form_fields}
    fields = []
    for field in payload.fields:
        previous = previous_fields.get(field.name, {})
        fields.append({
            **field.model_dump(),
            "required_status": field.required_status or "undetermined",
            "required": field.required_status == "required",
            "requirement_basis": previous.get("requirement_basis"),
            "requirement_source": previous.get("requirement_source"),
        })
    storage_schema = form.storage_schema
    if storage_schema is not None:
        try:
            validate_form_storage_schema(fields, FormStorageSchema.model_validate(storage_schema))
        except ValueError:
            storage_schema = None
    saved = await db.execute(
        update(Form)
        .where(
            Form.id == form_id,
            Form.status == "pending_review",
            Form.draft_revision == payload.draft_revision,
        )
        .values(
            title=payload.title.strip(),
            description=payload.description.strip(),
            form_fields=fields,
            storage_schema=storage_schema,
            reviewer_email=payload.reviewer_email.lower() if payload.reviewer_email else None,
            draft_revision=Form.draft_revision + 1,
        )
    )
    if saved.rowcount != 1:
        raise HTTPException(status_code=409, detail="This draft changed. Reload it before saving.")
    await db.commit()
    await db.refresh(form)
    return as_form_read(form)


@app.post("/api/forms/{form_id}/approve", response_model=FormRead)
async def approve_form(
    form_id: str,
    draft_revision: int | None = Query(default=None, ge=0),
    user: HRUser = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> FormRead:
    form = await get_owned_form(form_id, user, db)
    if form.status != "pending_review":
        raise HTTPException(status_code=409, detail="This form has already been approved.")
    if draft_revision is not None and draft_revision != form.draft_revision:
        raise HTTPException(status_code=409, detail="This draft changed. Reload it before publishing.")
    fields = draft_fields(form)
    if not fields:
        raise HTTPException(status_code=422, detail="Add at least one field before publishing.")
    undetermined = [field["label"] for field in fields if field["required_status"] == "undetermined"]
    if undetermined:
        raise HTTPException(
            status_code=422,
            detail=f"Decide whether these fields are required: {', '.join(undetermined)}.",
        )
    if not form.reviewer_email:
        raise HTTPException(status_code=422, detail="Choose a reviewer email before publishing.")
    for field in fields:
        options = field.get("options", [])
        if (
            (field["type"] in {"select", "radio"} and not options)
            or any(not option.strip() for option in options)
            or len(options) != len(set(options))
        ):
            raise HTTPException(
                status_code=422, detail=f"Enter distinct, non-empty choices for {field['label']}."
            )
    storage_schema = (
        FormStorageSchema.model_validate(form.storage_schema)
        if form.storage_schema is not None
        else await generate_form_storage_schema(form)
    )
    if form.previous_version_id is not None:
        # Acquire the same write lock as submissions and invitations to the previous version.
        await db.execute(
            update(Form).where(Form.id == form.previous_version_id).values(status=Form.status)
            .execution_options(synchronize_session=False)
        )
    approval = await db.execute(
        update(Form)
        .where(
            Form.id == form_id,
            Form.status == "pending_review",
            Form.draft_revision == form.draft_revision,
        )
        .values(
            storage_schema=storage_schema.model_dump(mode="json"),
            status="approved",
            approved_at=datetime.now(UTC),
        )
    )
    if approval.rowcount != 1:
        raise HTTPException(status_code=409, detail="This draft changed. Reload it before publishing.")
    await create_form_response_table(db, form_id, storage_schema)
    await db.commit()
    await db.refresh(form)
    return as_form_read(form)


def as_email_invitation_read(
    invitation: FormInvitation,
    respondent: Respondent,
    submission: FormSubmission | None = None,
    review: SubmissionReview | None = None,
) -> EmailInvitationRead:
    return EmailInvitationRead(
        id=invitation.id,
        recipient_email=respondent.email,
        first_name=submission.respondent_first_name if submission is not None else None,
        last_name=submission.respondent_last_name if submission is not None else None,
        status=invitation.status,
        created_at=invitation.created_at,
        review_submission_id=review.submission_id if review is not None else None,
    )


def as_submission_read(submission: FormSubmission, review: SubmissionReview | None) -> SubmissionRead:
    return SubmissionRead(
        id=submission.id,
        respondent_type=submission.respondent_type,
        responses=submission.response_data,
        submitted_at=submission.submitted_at,
        respondent_email=submission.respondent_email,
        respondent_first_name=submission.respondent_first_name,
        respondent_last_name=submission.respondent_last_name,
        review=review,
    )


async def finish_submission(
    db: AsyncSession, form: Form, submission: FormSubmission, reviewer_email: str | None,
) -> SubmissionRead:
    await db.flush()
    await persist_form_response(db, form, submission)
    review = SubmissionReview(
        submission_id=submission.id,
        reviewer_email=reviewer_email.strip().lower() if reviewer_email else "",
        af_status="pending",
    )
    db.add(review)
    await db.commit()
    if review.reviewer_email:
        await notify_reviewer(db, review)
    return as_submission_read(submission, review)


async def get_public_invitation(token: str, db: AsyncSession) -> FormInvitation:
    invitation = await db.scalar(
        select(FormInvitation).where(
            FormInvitation.token_hash == hash_invitation_token(token)
        )
        .execution_options(populate_existing=True)
    )
    if invitation is None:
        raise HTTPException(status_code=404, detail="Invitation not found.")
    return invitation


async def require_invitation_session(
    invitation: FormInvitation,
    credentials: HTTPAuthorizationCredentials | None,
    db: AsyncSession,
) -> Respondent:
    if credentials is None or invitation.session_token_hash is None:
        raise HTTPException(status_code=401, detail="Verify your email to continue.")
    if (
        invitation.session_expires_at is None
        or as_utc(invitation.session_expires_at) <= datetime.now(UTC)
        or not hmac.compare_digest(
            invitation.session_token_hash,
            hash_invitation_token(credentials.credentials),
        )
    ):
        raise HTTPException(status_code=401, detail="Your verification session has expired.")
    respondent = await db.get(Respondent, invitation.respondent_id)
    if respondent is None:
        raise HTTPException(status_code=404, detail="Recipient profile not found.")
    return respondent


@app.get(
    "/api/forms/{form_id}/email-invitations",
    response_model=list[EmailInvitationRead],
)
async def list_form_email_invitations(
    form_id: str,
    user: HRUser = Depends(require_forms_access),
    db: AsyncSession = Depends(get_db),
) -> list[EmailInvitationRead]:
    form = await db.get(Form, form_id)
    if form is None or (form.status != "approved" and form.owner_id != user.id):
        raise HTTPException(status_code=404, detail="Form not found.")
    query = (
        select(FormInvitation, Respondent, FormSubmission, SubmissionReview)
        .join(Respondent, Respondent.id == FormInvitation.respondent_id)
        .outerjoin(FormSubmission, FormSubmission.invitation_id == FormInvitation.id)
        .outerjoin(SubmissionReview, (
            (SubmissionReview.submission_id == FormSubmission.id)
            & (SubmissionReview.reviewer_email == user.email.lower())
        ))
        .where(FormInvitation.form_id == form_id)
        .order_by(FormInvitation.created_at.desc())
    )
    if not (is_admin(user) and form.owner_id == user.id):
        query = query.where(FormInvitation.invited_by_id == user.id)
    invitations = await db.execute(query)
    return [
        as_email_invitation_read(invitation, respondent, submission, review)
        for invitation, respondent, submission, review in invitations
    ]


@app.post(
    "/api/forms/{form_id}/email-invitations",
    response_model=EmailInvitationRead,
    status_code=status.HTTP_201_CREATED,
)
async def create_form_email_invitation(
    form_id: str,
    payload: EmailInvitationCreate,
    user: HRUser = Depends(require_forms_access),
    db: AsyncSession = Depends(get_db),
) -> EmailInvitationRead:
    if is_admin(user):
        raise HTTPException(status_code=403, detail="Only approved HR accounts can email form invitations.")
    form = await db.get(Form, form_id)
    if form is None or form.status != "approved" or form.storage_schema is None:
        raise HTTPException(status_code=404, detail="Published form not found.")
    await require_current_form(form, db)
    try:
        hash_verification_code(new_verification_code())
    except EmailConfigurationError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc

    email = str(payload.email).strip().lower()
    respondent = await db.scalar(
        select(Respondent).where(Respondent.email == email)
    )
    if respondent is None:
        respondent = Respondent(email=email)
        db.add(respondent)
        await db.flush()
    existing = await db.scalar(
        select(FormInvitation).where(
            FormInvitation.form_id == form_id,
            FormInvitation.respondent_id == respondent.id,
        )
    )
    if existing is not None:
        raise HTTPException(status_code=409, detail="This recipient has already been invited.")

    raw_token = new_invitation_token()
    invitation = FormInvitation(
        form_id=form.id,
        respondent_id=respondent.id,
        token_hash=hash_invitation_token(raw_token),
        invited_by_id=user.id,
        reviewer_email=user.email,
        status="sent",
    )
    db.add(invitation)
    try:
        await db.commit()
        await db.refresh(invitation)
    except Exception:
        await db.rollback()
        raise

    try:
        await send_form_invitation(email, form.title, raw_token)
    except EmailConfigurationError as exc:
        await db.delete(invitation)
        await db.commit()
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except EmailDeliveryError as exc:
        await db.delete(invitation)
        await db.commit()
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    return as_email_invitation_read(invitation, respondent)


@app.get(
    "/api/public/form-invitations/{token}",
    response_model=PublicInvitationRead,
)
async def read_public_invitation(
    token: str,
    response: Response,
    db: AsyncSession = Depends(get_db),
) -> PublicInvitationRead:
    invitation = await get_public_invitation(token, db)
    form = await db.get(Form, invitation.form_id)
    respondent = await db.get(Respondent, invitation.respondent_id)
    if form is None or respondent is None:
        raise HTTPException(status_code=404, detail="Invitation not found.")
    email = respondent.email
    local, separator, domain = email.partition("@")
    hint = f"{local[:1]}{'*' * max(2, len(local) - 1)}@{domain}" if separator else "your email"
    response.headers["Cache-Control"] = "no-store"
    return PublicInvitationRead(
        form_title=form.title,
        recipient_hint=hint,
        verify_after_fill=invitation.invited_by_id is not None,
        submitted=invitation.status == "submitted",
    )


@app.get("/api/public/form-invitations/{token}/blank-form", response_model=PublicFormRead)
async def read_blank_invited_form(
    token: str, response: Response, db: AsyncSession = Depends(get_db)
) -> PublicFormRead:
    invitation = await get_public_invitation(token, db)
    if invitation.invited_by_id is None or invitation.status == "submitted":
        raise HTTPException(status_code=404, detail="This invitation does not have a blank form.")
    form = await db.get(Form, invitation.form_id)
    if form is None or form.status != "approved":
        raise HTTPException(status_code=404, detail="Form not found.")
    response.headers["Cache-Control"] = "no-store"
    return PublicFormRead(
        title=form.title, description=form.description, fields=form_entry_fields(form.title, form.form_fields),
        submission_url=app.url_path_for("complete_invited_response", token=token),
    )


@app.post("/api/public/form-invitations/{token}/request-code")
async def request_invitation_code(
    token: str,
    db: AsyncSession = Depends(get_db),
    draft: InvitedResponseDraft | None = None,
) -> dict[str, str]:
    invitation = await get_public_invitation(token, db)
    now = datetime.now(UTC)
    if (
        invitation.code_requested_at is not None
        and as_utc(invitation.code_requested_at) + INVITATION_CODE_RESEND_DELAY > now
    ):
        raise HTTPException(status_code=429, detail="Wait before requesting another verification code.")
    respondent = await db.get(Respondent, invitation.respondent_id)
    form = await db.get(Form, invitation.form_id)
    if respondent is None or form is None:
        raise HTTPException(status_code=404, detail="Invitation not found.")
    after_fill = invitation.invited_by_id is not None and invitation.status != "submitted"
    if after_fill and draft is None:
        raise HTTPException(status_code=422, detail="Fill in the form before requesting a code.")
    draft_hash = None
    code = new_verification_code()
    try:
        code_hash = hash_verification_code(code)
        if after_fill:
            validate_submission(form, draft.responses)
            normalize_signature_png(draft.signature_png)
            draft_hash = hash_invitation_draft(invitation.id, draft.model_dump(exclude_none=True))
    except EmailConfigurationError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc

    previous_status = invitation.status
    requested = await db.execute(
        update(FormInvitation)
        .where(
            FormInvitation.id == invitation.id,
            FormInvitation.status == previous_status,
            or_(
                FormInvitation.code_requested_at.is_(None),
                FormInvitation.code_requested_at <= now - INVITATION_CODE_RESEND_DELAY,
            ),
        )
        .values(
            status="in_progress" if after_fill else previous_status,
            draft_hash=draft_hash,
            code_hash=code_hash,
            code_expires_at=now + INVITATION_CODE_LIFETIME,
            code_requested_at=now,
            code_attempts=0,
        )
        .execution_options(synchronize_session=False)
    )
    if requested.rowcount != 1:
        raise HTTPException(status_code=429, detail="Wait before requesting another verification code.")
    await db.commit()
    try:
        await send_verification_code(respondent.email, form.title, code)
    except (EmailConfigurationError, EmailDeliveryError) as exc:
        await db.execute(
            update(FormInvitation)
            .where(FormInvitation.id == invitation.id, FormInvitation.code_hash == code_hash)
            .values(
                status=previous_status, draft_hash=None, code_hash=None,
                code_expires_at=None, code_requested_at=None,
            )
            .execution_options(synchronize_session=False)
        )
        await db.commit()
        raise HTTPException(
            status_code=503 if isinstance(exc, EmailConfigurationError) else 502, detail=str(exc)
        ) from exc
    return {"status": "code_sent"}


def usable_invitation_code(invitation: FormInvitation, now: datetime):
    return (
        FormInvitation.id == invitation.id,
        FormInvitation.code_hash == invitation.code_hash,
        FormInvitation.code_expires_at > now,
        FormInvitation.code_attempts < MAX_INVITATION_CODE_ATTEMPTS,
        FormInvitation.status == invitation.status,
    )


async def check_invitation_code(
    invitation: FormInvitation, code: str, now: datetime, db: AsyncSession
) -> None:
    if (
        invitation.code_hash is None
        or invitation.code_expires_at is None
        or as_utc(invitation.code_expires_at) <= now
        or invitation.code_attempts >= MAX_INVITATION_CODE_ATTEMPTS
    ):
        raise HTTPException(status_code=410, detail="Request a new verification code.")
    if not hmac.compare_digest(invitation.code_hash, hash_verification_code(code)):
        await db.execute(
            update(FormInvitation)
            .where(*usable_invitation_code(invitation, now))
            .values(code_attempts=FormInvitation.code_attempts + 1)
            .execution_options(synchronize_session=False)
        )
        await db.commit()
        raise HTTPException(status_code=401, detail="The verification code is incorrect.")


@app.post(
    "/api/public/form-invitations/{token}/verify",
    response_model=InvitationSessionRead,
)
async def verify_invitation_code(
    token: str,
    payload: InvitationCodeVerify,
    db: AsyncSession = Depends(get_db),
) -> InvitationSessionRead:
    invitation = await get_public_invitation(token, db)
    now = datetime.now(UTC)
    if invitation.invited_by_id is not None and invitation.status != "submitted":
        raise HTTPException(status_code=409, detail="Enter the code to submit the completed form.")
    await check_invitation_code(invitation, payload.code, now, db)

    respondent = await db.get(Respondent, invitation.respondent_id)
    if respondent is None:
        raise HTTPException(status_code=404, detail="Recipient profile not found.")
    session_token = new_invitation_token()
    submitted = invitation.status == "submitted"
    verified = await db.execute(
        update(FormInvitation)
        .where(*usable_invitation_code(invitation, now))
        .values(
            status="submitted" if submitted else "in_progress",
            session_token_hash=hash_invitation_token(session_token),
            session_expires_at=now + INVITATION_SESSION_LIFETIME,
            code_hash=None, code_expires_at=None, code_attempts=0,
        )
        .execution_options(synchronize_session=False)
    )
    if verified.rowcount != 1:
        raise HTTPException(status_code=409, detail="This verification code has changed or already been used.")
    await db.commit()
    return InvitationSessionRead(
        session_token=session_token,
        profile_required=not (respondent.first_name and respondent.last_name),
        submitted=submitted,
    )


@app.get(
    "/api/public/form-invitations/{token}/form",
    response_model=PublicFormRead,
)
async def read_invited_form(
    token: str,
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    db: AsyncSession = Depends(get_db),
) -> PublicFormRead:
    invitation = await get_public_invitation(token, db)
    respondent = await require_invitation_session(invitation, credentials, db)
    if not respondent.first_name or not respondent.last_name:
        raise HTTPException(status_code=409, detail="Complete your recipient profile first.")
    if invitation.status == "submitted":
        raise HTTPException(status_code=409, detail="This form has already been submitted.")
    form = await db.get(Form, invitation.form_id)
    if form is None:
        raise HTTPException(status_code=404, detail="Form not found.")
    return PublicFormRead(
        title=form.title,
        description=form.description,
        fields=form_entry_fields(form.title, form.form_fields),
        submission_url=app.url_path_for("submit_invited_form", token=token),
    )


@app.post("/api/public/form-invitations/{token}/profile")
async def update_invited_respondent_profile(
    token: str,
    payload: RespondentProfileCreate,
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    db: AsyncSession = Depends(get_db),
) -> dict[str, str]:
    invitation = await get_public_invitation(token, db)
    respondent = await require_invitation_session(invitation, credentials, db)
    respondent.first_name = payload.first_name.strip()
    respondent.last_name = payload.last_name.strip()
    if not respondent.first_name or not respondent.last_name:
        raise HTTPException(status_code=422, detail="Enter your first and last name.")
    await db.commit()
    return {"status": "profile_saved"}


@app.get(
    "/api/public/form-invitations/{token}/submission-status",
    response_model=SubmissionStatusRead,
)
async def read_invited_submission_status(
    token: str,
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    db: AsyncSession = Depends(get_db),
) -> SubmissionStatusRead:
    invitation = await get_public_invitation(token, db)
    await require_invitation_session(invitation, credentials, db)
    row = (
        await db.execute(
            select(FormSubmission, SubmissionReview)
            .outerjoin(SubmissionReview, SubmissionReview.submission_id == FormSubmission.id)
            .where(FormSubmission.invitation_id == invitation.id)
        )
    ).one_or_none()
    if row is None:
        raise HTTPException(status_code=404, detail="No response has been submitted.")
    submission, review = row
    return SubmissionStatusRead(submitted_at=submission.submitted_at, review=review)


@app.post(
    "/api/public/form-invitations/{token}/complete",
    response_model=InvitedResponseReceipt,
    status_code=status.HTTP_201_CREATED,
)
async def complete_invited_response(
    token: str,
    payload: InvitedResponseCompletion,
    response: Response,
    db: AsyncSession = Depends(get_db),
) -> InvitedResponseReceipt:
    invitation = await get_public_invitation(token, db)
    if invitation.status == "submitted":
        raise HTTPException(status_code=409, detail="This form has already been submitted.")
    if invitation.invited_by_id is None or invitation.draft_hash is None:
        raise HTTPException(status_code=409, detail="Fill in the form and request a verification code.")
    now = datetime.now(UTC)
    await check_invitation_code(invitation, payload.code, now, db)
    draft = payload.draft
    draft_hash = hash_invitation_draft(invitation.id, draft.model_dump(exclude_none=True))
    if not hmac.compare_digest(invitation.draft_hash, draft_hash):
        raise HTTPException(status_code=409, detail="The response changed. Request a new code for these answers.")
    form = await db.get(Form, invitation.form_id)
    respondent = await db.get(Respondent, invitation.respondent_id)
    if form is None or form.status != "approved" or respondent is None:
        raise HTTPException(status_code=404, detail="This form is unavailable.")
    validate_submission(form, draft.responses, verified_draft=True)
    signature_image = normalize_signature_png(draft.signature_png)
    session_token = new_invitation_token()
    completed = await db.execute(
        update(FormInvitation)
        .where(*usable_invitation_code(invitation, now), FormInvitation.draft_hash == draft_hash)
        .values(
            status="submitted", draft_hash=None, code_hash=None, code_expires_at=None,
            code_attempts=0, session_token_hash=hash_invitation_token(session_token),
            session_expires_at=now + INVITATION_SESSION_LIFETIME,
        )
        .execution_options(synchronize_session=False)
    )
    if completed.rowcount != 1:
        raise HTTPException(status_code=409, detail="The verification code changed or was already used.")
    respondent.first_name = draft.first_name
    respondent.last_name = draft.last_name
    submission = FormSubmission(
        form_id=form.id,
        respondent_type="employer",
        invitation_id=invitation.id,
        respondent_email=respondent.email,
        respondent_first_name=draft.first_name,
        respondent_last_name=draft.last_name,
        respondent_phone=draft.phone,
        signature_image=signature_image,
        response_data=draft.responses,
    )
    db.add(submission)
    saved = await finish_submission(db, form, submission, invitation.reviewer_email or form.reviewer_email)
    response.headers["Cache-Control"] = "no-store"
    return InvitedResponseReceipt(
        submission_id=saved.id, submitted_at=saved.submitted_at,
        review=saved.review, session_token=session_token,
    )


@app.post(
    "/api/public/form-invitations/{token}/submissions",
    response_model=SubmissionRead,
    status_code=status.HTTP_201_CREATED,
)
async def submit_invited_form(
    token: str,
    payload: SubmissionCreate,
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    db: AsyncSession = Depends(get_db),
) -> SubmissionRead:
    invitation = await get_public_invitation(token, db)
    if invitation.invited_by_id is not None:
        raise HTTPException(status_code=409, detail="Use the verification code to submit this invitation.")
    respondent = await require_invitation_session(invitation, credentials, db)
    if invitation.status == "submitted":
        raise HTTPException(status_code=409, detail="This form has already been submitted.")
    form = await db.get(Form, invitation.form_id)
    if form is None or form.status != "approved":
        raise HTTPException(status_code=409, detail="This form is not accepting responses.")
    validate_submission(form, payload.responses)
    submission = FormSubmission(
        form_id=form.id,
        respondent_type="employer",
        invitation_id=invitation.id,
        respondent_email=respondent.email,
        respondent_first_name=respondent.first_name,
        respondent_last_name=respondent.last_name,
        signature_image=normalize_signature_png(payload.signature_png),
        response_data=payload.responses,
    )
    db.add(submission)
    invitation.status = "submitted"
    return await finish_submission(db, form, submission, form.reviewer_email)


@app.post("/api/forms/{form_id}/submissions/hr", response_model=SubmissionRead, status_code=201)
async def submit_as_hr(
    form_id: str,
    payload: SubmissionCreate,
    user: HRUser = Depends(require_forms_access),
    db: AsyncSession = Depends(get_db),
) -> SubmissionRead:
    form = await db.get(Form, form_id)
    if form is None or form.status != "approved" or form.storage_schema is None:
        raise HTTPException(status_code=404, detail="Published form not found.")
    await require_current_form(form, db)
    validate_submission(form, payload.responses)

    submission = FormSubmission(
        form_id=form.id,
        respondent_type="hr",
        respondent_user_id=user.id,
        respondent_email=user.email,
        signature_image=normalize_signature_png(payload.signature_png),
        response_data=payload.responses,
    )
    db.add(submission)
    return await finish_submission(db, form, submission, form.reviewer_email)


@app.get("/api/forms/{form_id}/submissions", response_model=list[SubmissionRead])
async def list_submissions(
    form_id: str,
    filters: str | None = Query(default=None, max_length=8192),
    user: HRUser = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> list[SubmissionRead]:
    form = await get_owned_form(form_id, user, db)
    filter_specs: list[SubmissionFilter] = []
    if filters:
        try:
            raw_filters = json.loads(filters)
            if not isinstance(raw_filters, list) or len(raw_filters) > 20:
                raise ValueError("Provide no more than 20 filters.")
            filter_specs = [SubmissionFilter.model_validate(item) for item in raw_filters]
        except (json.JSONDecodeError, ValidationError, ValueError) as exc:
            raise HTTPException(
                status_code=422,
                detail="Filters must be a JSON array with at most 20 valid filter rules.",
            ) from exc

    submission_ids_query = select(FormSubmission.id).where(FormSubmission.form_id == form_id)
    if filter_specs:
        if form.storage_schema is None:
            raise HTTPException(
                status_code=409,
                detail="Approve this form before filtering responses.",
            )
        storage_schema = FormStorageSchema.model_validate(form.storage_schema)
        validate_form_storage_schema(form.form_fields, storage_schema)
        storage_fields = {field.name: field for field in storage_schema.fields}
        try:
            expressions = []
            table = form_response_table(form.id, storage_schema)
            for filter_spec in filter_specs:
                storage_field = storage_fields.get(filter_spec.field)
                if storage_field is None:
                    raise ValueError(f"Unknown filter field '{filter_spec.field}'.")
                expressions.append(
                    submission_filter_expression(
                        table,
                        storage_field,
                        filter_spec.operator,
                        filter_spec.value,
                    )
                )
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        matching_ids = select(table.c.submission_id).where(*expressions)
        submission_ids_query = submission_ids_query.where(FormSubmission.id.in_(matching_ids))

    rows = await db.execute(
        select(FormSubmission, SubmissionReview)
        .outerjoin(SubmissionReview, SubmissionReview.submission_id == FormSubmission.id)
        .where(
            FormSubmission.id.in_(submission_ids_query),
        )
        .order_by(FormSubmission.submitted_at.desc())
    )
    return [as_submission_read(submission, review) for submission, review in rows]














