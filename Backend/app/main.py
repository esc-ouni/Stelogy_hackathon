import asyncio
import logging
import os
import zlib
from contextlib import asynccontextmanager
from io import BytesIO
from typing import Annotated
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
    Request,
    UploadFile,
    status,
)
from sqlalchemy import inspect, select, text, update
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import defer

from app.database import Base, SessionLocal, engine, get_db
from app.documents import document_request, generation_models
from app.generation_notifications import notify_generation_complete, router as generation_notifications_router
from app.localization import enable_localization, translate_import_warning
from app.models import Form, FormGenerationJob, HRUser, TemplateWorkflow
from app.pagination import PageParams
from app.request_links import router as request_links_router
from app.roles import roles_for
from app.workflows import router
from app.schemas import FormGenerationJobRead, GeneratedForms, GenerationModelsRead, UserRead
from app.security import get_current_user

MAX_FILE_SIZE = 20 * 1024 * 1024
DOCX_CONTENT_TYPES_FILE = "[Content_Types].xml"
DOCX_MAIN_PART = "word/document.xml"
DOCX_MAIN_CONTENT_TYPE = (
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"
)
MAX_DOCX_CONTENT_TYPES_SIZE = 1024 * 1024
GENERATION_POLL_INTERVAL = 30
# Let the analysis service finish its local fallback and return the drafts after the model deadline.
GENERATION_RESPONSE_TIMEOUT = int(os.getenv("AI_ANALYSIS_TIMEOUT_SECONDS", "120")) + 30
logger = logging.getLogger(__name__)


def migrate_sqlite_schema(connection: Connection) -> None:
    inspector = inspect(connection)
    if "forms" in inspector.get_table_names():
        columns = {column["name"] for column in inspector.get_columns("forms")}
        if "source_job_id" not in columns:
            connection.execute(text("ALTER TABLE forms ADD COLUMN source_job_id VARCHAR(36)"))
    if "dossier_attachments" in inspector.get_table_names():
        if "field_name" not in {c["name"] for c in inspector.get_columns("dossier_attachments")}:
            connection.execute(text("ALTER TABLE dossier_attachments ADD COLUMN field_name VARCHAR(64)"))
    if "template_workflows" in inspector.get_table_names():
        columns = {c["name"] for c in inspector.get_columns("template_workflows")}
        if "validator_proposal" not in columns:
            connection.execute(text("ALTER TABLE template_workflows ADD COLUMN validator_proposal JSON"))
        for column in ("validator_name", "validator_role"):
            if column not in columns:
                connection.execute(text(f"ALTER TABLE template_workflows ADD COLUMN {column} VARCHAR(100) NOT NULL DEFAULT ''"))
    if "signature_steps" in inspector.get_table_names():
        if "decision_digest" not in {c["name"] for c in inspector.get_columns("signature_steps")}:
            connection.execute(text("ALTER TABLE signature_steps ADD COLUMN decision_digest VARCHAR(64)"))
    if "dossiers" in inspector.get_table_names():
        if "language" not in {c["name"] for c in inspector.get_columns("dossiers")}:
            connection.execute(text("ALTER TABLE dossiers ADD COLUMN language VARCHAR(2) NOT NULL DEFAULT 'en'"))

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
    generation_wakeup = asyncio.Event()
    application.state.generation_wakeup = generation_wakeup
    worker_task = asyncio.create_task(generation_worker(generation_wakeup))
    try:
        yield
    finally:
        try:
            worker_task.cancel()
            await asyncio.gather(worker_task, return_exceptions=True)
        finally:
            await engine.dispose()

app = FastAPI(title="RH Flow API", version="0.1.0", lifespan=lifespan)
enable_localization(app)
app.include_router(generation_notifications_router)

def as_generation_job_read(job: FormGenerationJob) -> FormGenerationJobRead:
    return FormGenerationJobRead(
        id=job.id,
        source_filename=job.source_filename,
        model_id=job.model_id,
        status=job.status,
        form_id=job.form_id,
        form_ids=job.form_ids or ([job.form_id] if job.form_id else []),
        error=translate_import_warning(job.error),
        created_at=job.created_at,
        updated_at=job.updated_at,
    )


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


async def process_generation_job(job_id, filename, document, model):
    failure = None
    drafts = []
    try:
        response = await document_request(
            "/api/forms/generate", filename, document,
            timeout=GENERATION_RESPONSE_TIMEOUT, model=model, job_id=job_id,
        )
        if response.is_success:
            payload = response.json()
            drafts = GeneratedForms.model_validate(payload if "forms" in payload else {"forms": [payload]}).forms
        else:
            failure = str(response.json().get("detail", "Document analysis failed."))[:1000]
    except httpx.TimeoutException:
        failure = "Analysis timed out. Use the original Word file to review the draft, or try another model."
    except (httpx.HTTPError, ValueError, AttributeError, TypeError):
        failure = "Analysis could not be completed. Review the source and build the draft manually."

    async with SessionLocal() as db:
        job = await db.get(FormGenerationJob, job_id, options=[defer(FormGenerationJob.document_data)])
        if job is None or job.status != "processing":
            return
        forms = await store_generation_drafts(db, job, drafts, failure)
        await db.commit()
        if job.status == "completed":
            await notify_generation_complete(job.owner_id, job.id, forms)


async def store_generation_drafts(db, job, drafts=(), failure=None):
    forms = []
    for draft in drafts or (None,):
        validator = draft.validator if draft else None
        form = Form(
            owner_id=job.owner_id, source_job_id=job.id,
            title=draft.title if draft else job.source_filename,
            description=draft.description if draft else "",
            form_fields=[field.model_dump() for field in draft.fields] if draft else [],
        )
        db.add(form)
        await db.flush()
        forms.append({"id": form.id, "title": form.title})
        db.add(TemplateWorkflow(
            form_id=form.id, family_id=form.id, version=1, managers=[],
            validator_proposal=validator.model_dump() if validator else None,
            validator_email=validator.email.lower() if validator else "",
            validator_name=validator.name[:100] if validator else "",
            validator_role=validator.role[:100] if validator else "",
            signers=[step.model_dump() for step in draft.signers] if draft else [],
            allow_attachments=any(field["type"] == "attachment" for field in form.form_fields),
        ))
    job.form_ids = [form["id"] for form in forms]
    job.form_id = job.form_ids[0]
    warnings = list(dict.fromkeys(draft.analysis_warning for draft in drafts if draft.analysis_warning))
    if warnings:
        failure = " ".join(warnings)
    job.error = failure
    job.status = "failed" if failure and not any(draft.fields for draft in drafts) else "completed"
    return forms


async def generation_worker(wakeup: asyncio.Event) -> None:
    while True:
        wakeup.clear()
        async with SessionLocal() as db:
            job = await db.scalar(
                select(FormGenerationJob)
                .where(FormGenerationJob.status == "queued")
                .order_by(FormGenerationJob.created_at)
                .limit(1)
            )
            if job is not None:
                claimed = await db.execute(
                    update(FormGenerationJob)
                    .where(FormGenerationJob.id == job.id, FormGenerationJob.status == "queued")
                    .values(
                        status="processing" if job.document_data is not None else "failed",
                        error=None if job.document_data is not None else "The source document is unavailable. Please upload it again.",
                    )
                )
                await db.commit()
                if claimed.rowcount != 1 or job.document_data is None:
                    continue

        if job is None:
            try:
                await asyncio.wait_for(wakeup.wait(), timeout=GENERATION_POLL_INTERVAL)
            except TimeoutError:
                pass
        else:
            await process_generation_job(job.id, job.source_filename, job.document_data, job.model_id)


@app.get("/health")
@app.get("/api/health")
async def health_check() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/api/auth/me", response_model=UserRead)
async def current_user(user: HRUser = Depends(get_current_user)) -> UserRead:
    return UserRead(id=user.id, email=user.email, created_at=user.created_at, roles=roles_for(user))


@app.get("/api/form-generation-models", response_model=GenerationModelsRead)
async def available_generation_models(user: HRUser = Depends(get_current_user)) -> GenerationModelsRead:
    if "template_admin" not in roles_for(user):
        raise HTTPException(403, "Template administrator access required.")
    try:
        response = await generation_models()
        response.raise_for_status()
        return GenerationModelsRead.model_validate(response.json())
    except (httpx.HTTPError, ValueError):
        return GenerationModelsRead()


def selected_generation_model(model: str | None) -> str | None:
    if model is not None and not model.strip():
        raise HTTPException(422, "Select an AIHubMix model.")
    return model.strip() if model is not None else None


@app.post(
    "/api/forms/generate",
    response_model=FormGenerationJobRead,
    status_code=status.HTTP_202_ACCEPTED,
)
async def enqueue_form_generation(
    request: Request,
    file: UploadFile = File(...),
    model: str | None = FormParam(default=None, max_length=255),
    analyze: bool = FormParam(default=True),
    user: HRUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> FormGenerationJobRead:
    if "template_admin" not in roles_for(user):
        raise HTTPException(403, "Template administrator access required.")
    filename = (file.filename or "").replace("\\", "/").rsplit("/", 1)[-1]
    if not filename.lower().endswith(".docx"):
        raise HTTPException(status_code=415, detail="Upload a .docx document.")

    document = await file.read(MAX_FILE_SIZE + 1)
    if not document:
        raise HTTPException(status_code=422, detail="The Word file is empty.")
    if len(document) > MAX_FILE_SIZE:
        raise HTTPException(status_code=413, detail="DOCX files must be 20 MB or smaller.")
    if not await asyncio.to_thread(is_valid_docx, document):
        raise HTTPException(status_code=415, detail="Upload a valid .docx document.")
    job = FormGenerationJob(
        owner_id=user.id,
        source_filename=filename if len(filename) <= 255 else filename[:250] + filename[-5:],
        model_id=selected_generation_model(model),
        document_data=document,
        status="queued",
    )
    db.add(job)
    if not analyze:
        await db.flush()
        await store_generation_drafts(db, job)
    await db.commit()
    if analyze:
        request.app.state.generation_wakeup.set()
    return as_generation_job_read(job)


@app.post("/api/form-generation-jobs/{job_id}/retry", response_model=FormGenerationJobRead, status_code=202)
async def retry_form_generation(
    job_id: str,
    request: Request,
    model: str | None = FormParam(default=None, max_length=255),
    user: HRUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> FormGenerationJobRead:
    if "template_admin" not in roles_for(user):
        raise HTTPException(403, "Template administrator access required.")
    original = await db.scalar(select(FormGenerationJob).where(
        FormGenerationJob.id == job_id, FormGenerationJob.owner_id == user.id,
    ))
    if original is None:
        raise HTTPException(404, "Generation job not found.")
    if original.status not in {"failed", "completed"} or not original.error or not original.document_data:
        raise HTTPException(409, "This import has no incomplete analysis to retry.")
    job = FormGenerationJob(owner_id=user.id, source_filename=original.source_filename,
                            document_data=original.document_data, model_id=selected_generation_model(model))
    db.add(job)
    await db.commit()
    request.app.state.generation_wakeup.set()
    return as_generation_job_read(job)


@app.get("/api/form-generation-jobs", response_model=list[FormGenerationJobRead])
async def list_generation_jobs(
    page: Annotated[PageParams, Depends()],
    job_id: Annotated[list[str] | None, Query(max_length=50)] = None,
    user: HRUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> list[FormGenerationJobRead]:
    if "template_admin" not in roles_for(user):
        raise HTTPException(403, "Template administrator access required.")
    query = select(FormGenerationJob).options(defer(FormGenerationJob.document_data)).where(
        FormGenerationJob.owner_id == user.id,
    )
    if job_id is not None:
        query = query.where(FormGenerationJob.id.in_(job_id))
    jobs = await db.scalars(page.apply(query, FormGenerationJob))
    return [as_generation_job_read(job) for job in jobs]


@app.get("/api/form-generation-jobs/{job_id}", response_model=FormGenerationJobRead)
async def read_generation_job(
    job_id: str,
    user: HRUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> FormGenerationJobRead:
    if "template_admin" not in roles_for(user):
        raise HTTPException(403, "Template administrator access required.")
    job = await db.scalar(
        select(FormGenerationJob)
        .options(defer(FormGenerationJob.document_data))
        .where(FormGenerationJob.id == job_id, FormGenerationJob.owner_id == user.id)
    )
    if job is None:
        raise HTTPException(status_code=404, detail="Generation job not found.")
    return as_generation_job_read(job)


app.include_router(router)
app.include_router(request_links_router)
