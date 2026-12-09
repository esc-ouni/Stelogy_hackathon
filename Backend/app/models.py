from datetime import UTC, datetime
from uuid import uuid4

from sqlalchemy import DateTime, ForeignKey, Integer, JSON, LargeBinary, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


def new_id() -> str:
    return str(uuid4())


def now_utc() -> datetime:
    return datetime.now(UTC)


def as_utc(value: datetime) -> datetime:
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value


class HRUser(Base):
    __tablename__ = "hr_users"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    email: Mapped[str] = mapped_column(String(320), unique=True, index=True)
    clerk_user_id: Mapped[str | None] = mapped_column(String(255), unique=True, index=True, nullable=True)
    role: Mapped[str] = mapped_column(String(16), default="hr", server_default="hr")
    access_status: Mapped[str] = mapped_column(String(16), default="pending", server_default="pending")
    access_decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    access_decided_by_id: Mapped[str | None] = mapped_column(ForeignKey("hr_users.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now_utc)


class Form(Base):
    __tablename__ = "forms"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    owner_id: Mapped[str] = mapped_column(ForeignKey("hr_users.id", ondelete="CASCADE"), index=True)
    title: Mapped[str] = mapped_column(String(300))
    description: Mapped[str] = mapped_column(String(2000), default="")
    form_fields: Mapped[list[dict[str, object]]] = mapped_column("fields", JSON)
    storage_schema: Mapped[dict[str, object] | None] = mapped_column(JSON, nullable=True)
    reviewer_email: Mapped[str | None] = mapped_column(String(320), nullable=True)
    status: Mapped[str] = mapped_column(String(32), default="pending_review", index=True)
    version: Mapped[int] = mapped_column(Integer, default=1, server_default="1")
    draft_revision: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    previous_version_id: Mapped[str | None] = mapped_column(
        ForeignKey("forms.id"), nullable=True, unique=True, index=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now_utc)
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class FormGenerationJob(Base):
    __tablename__ = "form_generation_jobs"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    owner_id: Mapped[str] = mapped_column(ForeignKey("hr_users.id", ondelete="CASCADE"), index=True)
    source_filename: Mapped[str] = mapped_column(String(255))
    model_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
    document_data: Mapped[bytes | None] = mapped_column(LargeBinary, nullable=True)
    status: Mapped[str] = mapped_column(String(24), default="queued", index=True)
    progress_steps: Mapped[list[str] | None] = mapped_column(JSON, nullable=True)
    form_id: Mapped[str | None] = mapped_column(
        ForeignKey("forms.id", ondelete="SET NULL"), nullable=True, index=True
    )
    form_ids: Mapped[list[str] | None] = mapped_column(JSON, nullable=True)
    error: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now_utc)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=now_utc, onupdate=now_utc
    )


class FormSubmission(Base):
    __tablename__ = "form_submissions"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    form_id: Mapped[str] = mapped_column(ForeignKey("forms.id", ondelete="CASCADE"), index=True)
    respondent_type: Mapped[str] = mapped_column(String(16), default="hr")
    respondent_user_id: Mapped[str | None] = mapped_column(ForeignKey("hr_users.id"), nullable=True)
    invitation_id: Mapped[str | None] = mapped_column(
        ForeignKey("form_invitations.id", ondelete="SET NULL"), unique=True, nullable=True
    )
    respondent_email: Mapped[str | None] = mapped_column(String(320), nullable=True)
    respondent_first_name: Mapped[str | None] = mapped_column(String(100), nullable=True)
    respondent_last_name: Mapped[str | None] = mapped_column(String(100), nullable=True)
    respondent_phone: Mapped[str | None] = mapped_column(String(40), nullable=True)
    signature_image: Mapped[bytes | None] = mapped_column(LargeBinary, nullable=True, deferred=True)
    response_data: Mapped[dict[str, object]] = mapped_column("responses", JSON)
    submitted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now_utc)


class SubmissionReview(Base):
    __tablename__ = "submission_reviews"

    submission_id: Mapped[str] = mapped_column(
        ForeignKey("form_submissions.id", ondelete="CASCADE"), primary_key=True
    )
    reviewer_email: Mapped[str] = mapped_column(String(320), index=True)
    status: Mapped[str] = mapped_column(String(24), default="pending")
    hr_status: Mapped[str] = mapped_column(String(24), default="pending", server_default="pending")
    af_status: Mapped[str | None] = mapped_column(String(24), nullable=True)
    notification_status: Mapped[str] = mapped_column(String(16), default="pending")
    decided_by_id: Mapped[str | None] = mapped_column(
        ForeignKey("hr_users.id", ondelete="SET NULL"), nullable=True
    )
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    hr_decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    af_decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    af_decided_by_id: Mapped[str | None] = mapped_column(
        ForeignKey("hr_users.id", ondelete="SET NULL"), nullable=True
    )


class Respondent(Base):
    __tablename__ = "respondents"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    email: Mapped[str] = mapped_column(String(320), unique=True, index=True)
    first_name: Mapped[str | None] = mapped_column(String(100), nullable=True)
    last_name: Mapped[str | None] = mapped_column(String(100), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now_utc)


class FormInvitation(Base):
    __tablename__ = "form_invitations"
    __table_args__ = (
        UniqueConstraint("form_id", "respondent_id", name="uq_form_invitation_respondent"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    form_id: Mapped[str] = mapped_column(ForeignKey("forms.id", ondelete="CASCADE"), index=True)
    respondent_id: Mapped[str] = mapped_column(
        ForeignKey("respondents.id", ondelete="CASCADE"), index=True
    )
    invited_by_id: Mapped[str | None] = mapped_column(ForeignKey("hr_users.id"), nullable=True)
    reviewer_email: Mapped[str | None] = mapped_column(String(320), nullable=True)
    draft_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    status: Mapped[str] = mapped_column(String(24), default="sent", index=True)
    code_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    code_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    code_requested_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    code_attempts: Mapped[int] = mapped_column(Integer, default=0)
    session_token_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    session_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now_utc)
