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
    UploadFile,
    WebSocket,
    WebSocketDisconnect,
    status,
)
from fastapi.security import HTTPAuthorizationCredentials
from pydantic import ValidationError
from sqlalchemy import inspect, select, text, update
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import Base, SessionLocal, engine, get_db
from app.form_storage import (
    create_form_response_table,
    form_response_table,
    form_response_values,
    persist_form_response,
    submission_filter_expression,
    validate_form_storage_schema,
)
from app.models import (
    Form,
    FormGenerationJob,
    FormInvitation,
    FormSubmission,
    HRUser,
    Respondent,
)
from app.schemas import (
    EmailInvitationCreate,
    EmailInvitationRead,
    FormGenerationJobRead,
    GeneratedForms,
    InvitationCodeVerify,
    InvitationSessionRead,
    PublicFormRead,
    PublicInvitationRead,
    FormRead,
    FormStorageSchema,
    RespondentProfileCreate,
    SubmissionFilter,
    SubmissionCreate,
    SubmissionRead,
    UserRead,
)
from app.security import (
    bearer_scheme,
    get_clerk_hr_user,
    get_current_user,
)
from app.invitations import (
    EmailConfigurationError,
    EmailDeliveryError,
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

    if "hr_users" in inspector.get_table_names():
        columns = {column["name"] for column in inspector.get_columns("hr_users")}
        if "clerk_user_id" not in columns:
            connection.execute(text("ALTER TABLE hr_users ADD COLUMN clerk_user_id VARCHAR(255)"))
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


@asynccontextmanager
async def lifespan(application: FastAPI):
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
        if connection.dialect.name == "sqlite":
            await connection.run_sync(migrate_sqlite_schema)
            await connection.execute(
                update(FormGenerationJob)
                .where(
                    FormGenerationJob.status == "processing",
                    FormGenerationJob.document_data.is_not(None),
                )
                .values(status="queued")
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


def as_form_read(form: Form) -> FormRead:
    return FormRead(
        id=form.id,
        title=form.title,
        description=form.description,
        fields=form.form_fields,
        status=form.status,
        created_at=form.created_at,
        approved_at=form.approved_at,
        storage_schema=form.storage_schema,
    )


def as_generation_job_read(job: FormGenerationJob) -> FormGenerationJobRead:
    return FormGenerationJobRead(
        id=job.id,
        source_filename=job.source_filename,
        status=job.status,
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


def validate_submission(form: Form, responses: dict[str, Any]) -> None:
    form_fields = form.form_fields
    allowed_names = {field["name"] for field in form_fields}
    unknown_names = set(responses) - allowed_names
    if unknown_names:
        raise HTTPException(
            status_code=422,
            detail=f"Unknown form fields: {', '.join(sorted(unknown_names))}.",
        )

    missing = [
        field["label"]
        for field in form_fields
        if field.get("required")
        and (
            field["name"] not in responses
            or responses[field["name"]] is None
            or responses[field["name"]] == ""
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
            "fields": form.form_fields,
        }
    }
    try:
        async with httpx.AsyncClient(timeout=90.0) as client:
            response = await client.post(
                f"{STORAGE_AI_SERVICE_URL}/api/forms/schema/generate",
                json=payload,
            )
    except httpx.TimeoutException as exc:
        raise HTTPException(
            status_code=504,
            detail="Timed out while the storage AI service generated the database schema.",
        ) from exc
    except httpx.RequestError as exc:
        raise HTTPException(
            status_code=502,
            detail="Could not reach the storage AI service to generate the database schema.",
        ) from exc

    if response.status_code == 503:
        raise HTTPException(
            status_code=503,
            detail="AIHubMix is not configured in the storage AI service.",
        )
    if response.status_code != status.HTTP_200_OK:
        logger.error(
            "Storage AI service returned HTTP %s for form %s.",
            response.status_code,
            form.id,
        )
        raise HTTPException(
            status_code=502,
            detail="The storage AI service could not generate a database schema for this form.",
        )

    try:
        storage_schema = FormStorageSchema.model_validate(response.json())
        validate_form_storage_schema(form.form_fields, storage_schema)
    except (ValueError, ValidationError) as exc:
        logger.exception("Storage AI service returned an invalid schema for form %s.", form.id)
        raise HTTPException(
            status_code=502,
            detail="The storage AI service returned a schema incompatible with this form.",
        ) from exc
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


async def handle_generation_stream_event(
    job_id: str,
    event_type: str,
    payload: dict[str, object],
) -> bool:
    if event_type not in {"result", "error", "progress", "diagnostic"}:
        return False

    async with SessionLocal() as db:
        job = await db.get(FormGenerationJob, job_id)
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
            forms = [
                Form(
                    owner_id=job.owner_id,
                    title=generated.title,
                    description=generated.description,
                    form_fields=[field.model_dump() for field in generated.fields],
                    status="pending_review",
                )
                for generated in generated_forms
            ]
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

        notification: dict[str, object] = {"type": event_type, "job_id": job.id}
        if event_type == "diagnostic":
            notification["data"] = payload
        elif "message" in payload:
            notification["message"] = payload["message"]
        await websocket_manager.notify(job.owner_id, notification)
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
    return UserRead.model_validate(user)














@app.get("/api/ai/models")
async def list_ai_models(
    _user: HRUser = Depends(get_current_user),
) -> dict[str, object]:
    try:
        async with httpx.AsyncClient(timeout=20.0) as client:
            response = await client.get(f"{AI_SERVICE_URL}/api/models")
            response.raise_for_status()
    except httpx.TimeoutException as exc:
        raise HTTPException(status_code=504, detail="Timed out while loading AIHubMix models.") from exc
    except httpx.RequestError as exc:
        raise HTTPException(status_code=502, detail="Could not reach the AI service.") from exc
    except httpx.HTTPStatusError as exc:
        if exc.response.status_code == 503:
            raise HTTPException(status_code=503, detail="AIHubMix is not configured.") from exc
        raise HTTPException(status_code=502, detail="AIHubMix could not list models.") from exc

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
    user: HRUser = Depends(get_current_user),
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
        raise HTTPException(status_code=422, detail="Select an AIHubMix model.")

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
    user: HRUser = Depends(get_current_user),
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
    user: HRUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> FormGenerationJobRead:
    job = await db.get(FormGenerationJob, job_id)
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

    await websocket_manager.connect(user.id, websocket)
    try:
        while True:
            await websocket.receive_text()
    except WebSocketDisconnect:
        websocket_manager.disconnect(user.id, websocket)


@app.get("/api/forms", response_model=list[FormRead])
async def list_forms(
    user: HRUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> list[FormRead]:
    forms = await db.scalars(
        select(Form).where(Form.owner_id == user.id).order_by(Form.created_at.desc())
    )
    return [as_form_read(form) for form in forms]














@app.get("/api/forms/{form_id}", response_model=FormRead)
async def read_form(
    form_id: str,
    user: HRUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> FormRead:
    return as_form_read(await get_owned_form(form_id, user, db))


@app.post("/api/forms/{form_id}/approve", response_model=FormRead)
async def approve_form(
    form_id: str,
    user: HRUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> FormRead:
    form = await get_owned_form(form_id, user, db)
    if form.status != "pending_review":
        raise HTTPException(status_code=409, detail="This form has already been approved.")
    storage_schema = await generate_form_storage_schema(form)
    await create_form_response_table(db, form.id, storage_schema)
    form.storage_schema = storage_schema.model_dump(mode="json")
    form.status = "approved"
    form.approved_at = datetime.now(UTC)
    await db.commit()
    await db.refresh(form)
    return as_form_read(form)


def as_email_invitation_read(
    invitation: FormInvitation,
    respondent: Respondent,
) -> EmailInvitationRead:
    return EmailInvitationRead(
        id=invitation.id,
        recipient_email=respondent.email,
        first_name=respondent.first_name,
        last_name=respondent.last_name,
        status=invitation.status,
        created_at=invitation.created_at,
    )


def as_utc(value: datetime) -> datetime:
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value


async def get_public_invitation(token: str, db: AsyncSession) -> FormInvitation:
    invitation = await db.scalar(
        select(FormInvitation).where(
            FormInvitation.token_hash == hash_invitation_token(token)
        )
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
    user: HRUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> list[EmailInvitationRead]:
    await get_owned_form(form_id, user, db)
    invitations = await db.execute(
        select(FormInvitation, Respondent)
        .join(Respondent, Respondent.id == FormInvitation.respondent_id)
        .where(FormInvitation.form_id == form_id)
        .order_by(FormInvitation.created_at.desc())
    )
    return [
        as_email_invitation_read(invitation, respondent)
        for invitation, respondent in invitations
    ]


@app.post(
    "/api/forms/{form_id}/email-invitations",
    response_model=EmailInvitationRead,
    status_code=status.HTTP_201_CREATED,
)
async def create_form_email_invitation(
    form_id: str,
    payload: EmailInvitationCreate,
    user: HRUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> EmailInvitationRead:
    form = await get_owned_form(form_id, user, db)
    if form.status != "approved":
        raise HTTPException(status_code=409, detail="Approve this form before inviting recipients.")
    try:
        hash_verification_code(new_verification_code())
    except EmailConfigurationError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc

    email = str(payload.email).strip().lower()
    respondent = await db.scalar(
        select(Respondent).where(Respondent.email == email)
    )
    is_new_respondent = respondent is None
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
        await asyncio.to_thread(send_form_invitation, email, form.title, raw_token)
    except EmailConfigurationError as exc:
        await db.delete(invitation)
        if is_new_respondent:
            await db.delete(respondent)
        await db.commit()
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except EmailDeliveryError as exc:
        await db.delete(invitation)
        if is_new_respondent:
            await db.delete(respondent)
        await db.commit()
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    return as_email_invitation_read(invitation, respondent)


@app.get(
    "/api/public/form-invitations/{token}",
    response_model=PublicInvitationRead,
)
async def read_public_invitation(
    token: str,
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
    return PublicInvitationRead(form_title=form.title, recipient_hint=hint)


@app.post("/api/public/form-invitations/{token}/request-code")
async def request_invitation_code(
    token: str,
    db: AsyncSession = Depends(get_db),
) -> dict[str, str]:
    invitation = await get_public_invitation(token, db)
    if invitation.status == "submitted":
        raise HTTPException(status_code=409, detail="This form has already been submitted.")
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
    code = new_verification_code()
    try:
        code_hash = hash_verification_code(code)
        await asyncio.to_thread(send_verification_code, respondent.email, form.title, code)
    except EmailConfigurationError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except EmailDeliveryError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    invitation.code_hash = code_hash
    invitation.code_expires_at = now + INVITATION_CODE_LIFETIME
    invitation.code_requested_at = now
    invitation.code_attempts = 0
    await db.commit()
    return {"status": "code_sent"}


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
    if invitation.status == "submitted":
        raise HTTPException(status_code=409, detail="This form has already been submitted.")
    now = datetime.now(UTC)
    if (
        invitation.code_hash is None
        or invitation.code_expires_at is None
        or as_utc(invitation.code_expires_at) <= now
        or invitation.code_attempts >= MAX_INVITATION_CODE_ATTEMPTS
    ):
        raise HTTPException(status_code=410, detail="Request a new verification code.")
    submitted_hash = hash_verification_code(payload.code)
    if not hmac.compare_digest(invitation.code_hash, submitted_hash):
        invitation.code_attempts += 1
        await db.commit()
        raise HTTPException(status_code=401, detail="The verification code is incorrect.")

    respondent = await db.get(Respondent, invitation.respondent_id)
    if respondent is None:
        raise HTTPException(status_code=404, detail="Recipient profile not found.")
    session_token = new_invitation_token()
    invitation.session_token_hash = hash_invitation_token(session_token)
    invitation.session_expires_at = now + INVITATION_SESSION_LIFETIME
    invitation.code_hash = None
    invitation.code_expires_at = None
    invitation.code_attempts = 0
    invitation.status = "in_progress"
    await db.commit()
    return InvitationSessionRead(
        session_token=session_token,
        profile_required=not (respondent.first_name and respondent.last_name),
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
        fields=form.form_fields,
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
        response_data=payload.responses,
    )
    db.add(submission)
    await db.flush()
    await persist_form_response(db, form, submission)
    invitation.status = "submitted"
    await db.commit()
    await db.refresh(submission)
    return SubmissionRead(
        id=submission.id,
        respondent_type="employer",
        responses=submission.response_data,
        submitted_at=submission.submitted_at,
        respondent_email=respondent.email,
        respondent_first_name=respondent.first_name,
        respondent_last_name=respondent.last_name,
    )


@app.post("/api/forms/{form_id}/submissions/hr", response_model=SubmissionRead, status_code=201)
async def submit_as_hr(
    form_id: str,
    payload: SubmissionCreate,
    user: HRUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> SubmissionRead:
    form = await get_owned_form(form_id, user, db)
    if form.status != "approved":
        raise HTTPException(status_code=409, detail="Approve this form before filling it.")
    validate_submission(form, payload.responses)

    submission = FormSubmission(
        form_id=form.id,
        respondent_type="hr",
        response_data=payload.responses,
    )
    db.add(submission)
    await db.flush()
    await persist_form_response(db, form, submission)
    await db.commit()
    await db.refresh(submission)
    return SubmissionRead(
        id=submission.id,
        respondent_type=submission.respondent_type,
        responses=submission.response_data,
        submitted_at=submission.submitted_at,
    )


@app.get("/api/forms/{form_id}/submissions", response_model=list[SubmissionRead])
async def list_submissions(
    form_id: str,
    filters: str | None = Query(default=None, max_length=8192),
    user: HRUser = Depends(get_current_user),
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
                detail="Filtering is available only for forms approved after typed storage was enabled.",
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

    rows = await db.scalars(
        select(FormSubmission)
        .where(
            FormSubmission.id.in_(submission_ids_query),
        )
        .order_by(FormSubmission.submitted_at.desc())
    )
    return [
        SubmissionRead(
            id=submission.id,
            respondent_type=submission.respondent_type,
            responses=submission.response_data,
            submitted_at=submission.submitted_at,
            respondent_email=submission.respondent_email,
            respondent_first_name=submission.respondent_first_name,
            respondent_last_name=submission.respondent_last_name,
        )
        for submission in rows
    ]














