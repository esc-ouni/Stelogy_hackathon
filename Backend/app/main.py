import asyncio
import logging
import os
import uuid
import zlib
from contextlib import asynccontextmanager
from io import BytesIO
from xml.etree import ElementTree
from zipfile import BadZipFile, ZipFile

import httpx
from fastapi import (
    Depends,
    FastAPI,
    File,
    Form as FormParam,
    HTTPException,
    UploadFile,
    status,
)
from sqlalchemy import inspect, select, text, update
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import Base, SessionLocal, engine, get_db
from app.models import Form, FormGenerationJob, HRUser, TemplateWorkflow
from app.roles import roles_for
from app.workflows import router
from app.schemas import FormGenerationJobRead, GeneratedForms, UserRead
from app.security import get_current_user

MAX_FILE_SIZE = 20 * 1024 * 1024
AI_SERVICE_URL = os.getenv("AI_SERVICE_URL", "http://ai-service:8001").rstrip("/")
DOCX_CONTENT_TYPES_FILE = "[Content_Types].xml"
DOCX_MAIN_PART = "word/document.xml"
DOCX_MAIN_CONTENT_TYPE = (
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"
)
MAX_DOCX_CONTENT_TYPES_SIZE = 1024 * 1024
GENERATION_POLL_INTERVAL = 0.5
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
        if "validator_proposal" not in {c["name"] for c in inspector.get_columns("template_workflows")}:
            connection.execute(text("ALTER TABLE template_workflows ADD COLUMN validator_proposal JSON"))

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
        async with httpx.AsyncClient(timeout=300) as client:
            response = await client.post(
                f"{AI_SERVICE_URL}/api/forms/generate",
                files={"file": (filename, document)},
                data={"model": model} if model else {},
            )
        if response.is_success:
            payload = response.json()
            drafts = GeneratedForms.model_validate(payload if "forms" in payload else {"forms": [payload]}).forms
        else:
            failure = str(response.json().get("detail", "Document analysis failed."))[:1000]
    except (httpx.HTTPError, ValueError, AttributeError, TypeError):
        failure = "Analysis could not be completed. Review the source and build the draft manually."

    async with SessionLocal() as db:
        job = await db.get(FormGenerationJob, job_id)
        if job is None or job.status != "processing":
            return
        ids = []
        for draft in drafts or [None]:
            form = Form(
                owner_id=job.owner_id, source_job_id=job.id,
                title=draft.title if draft else filename[:300],
                description=draft.description if draft else "",
                form_fields=[field.model_dump() for field in draft.fields] if draft else [],
            )
            db.add(form)
            await db.flush()
            ids.append(form.id)
            db.add(TemplateWorkflow(
                form_id=form.id, family_id=form.id, version=1, managers=[],
                validator_proposal=draft.validator.model_dump() if draft and draft.validator else None,
                validator_email=draft.validator.email.lower() if draft and draft.validator else "",
                signers=[step.model_dump() for step in draft.signers] if draft else [],
                allow_attachments=any(field["type"] == "attachment" for field in form.form_fields),
            ))
        job.form_ids = ids
        job.form_id = ids[0]
        job.error = failure
        job.status = "failed" if failure else "completed"
        await db.commit()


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
    return UserRead(id=user.id, email=user.email, created_at=user.created_at, roles=roles_for(user))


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
    if "template_admin" not in roles_for(user):
        raise HTTPException(403, "Template administrator access required.")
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
    if "template_admin" not in roles_for(user):
        raise HTTPException(403, "Template administrator access required.")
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
    if "template_admin" not in roles_for(user):
        raise HTTPException(403, "Template administrator access required.")
    job = await db.get(FormGenerationJob, job_id)
    if job is None or job.owner_id != user.id:
        raise HTTPException(status_code=404, detail="Generation job not found.")
    return as_generation_job_read(job)


app.include_router(router)
