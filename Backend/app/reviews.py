import logging
import os
from urllib.parse import quote

import httpx
from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy import case, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import undefer

from app.database import get_db
from app.form_visibility import visible_form_fields
from app.invitations import (
    EmailConfigurationError,
    EmailDeliveryError,
    send_review_invitation,
    send_review_rejection,
)
from app.models import Form, FormSubmission, HRUser, SubmissionReview, as_utc, now_utc
from app.schemas import ReviewDecision, ReviewDetail, ReviewRead
from app.security import require_workspace_access, workspace_role
from app.signatures import encode_signature_png

router = APIRouter(prefix="/api/submission-reviews")
logger = logging.getLogger(__name__)
PDF_GENERATOR_URL = os.getenv("PDF_GENERATOR_URL", "http://pdf-generator:8003").rstrip("/")


async def notify_reviewer(db: AsyncSession, review: SubmissionReview) -> None:
    try:
        await send_review_invitation(review.reviewer_email, review.submission_id)
    except (EmailConfigurationError, EmailDeliveryError):
        review.notification_status = "failed"
    else:
        review.notification_status = "sent"
    await db.commit()


def review_assignment(user: HRUser):
    role = workspace_role(user)
    if role == "af":
        return SubmissionReview.af_status.is_not(None)
    assigned = SubmissionReview.reviewer_email == user.email.lower()
    return or_(assigned, SubmissionReview.reviewer_email == "") if role == "hr" else assigned


def assigned_reviews(user: HRUser):
    return (
        select(SubmissionReview, FormSubmission, Form)
        .join(FormSubmission, FormSubmission.id == SubmissionReview.submission_id)
        .join(Form, Form.id == FormSubmission.form_id)
        .where(review_assignment(user))
    )


def review_read(review: SubmissionReview, submission: FormSubmission, form: Form, user: HRUser) -> ReviewRead:
    name = " ".join(part for part in (submission.respondent_first_name, submission.respondent_last_name) if part)
    phone = submission.respondent_phone
    if not phone:
        # Older submissions and forms with a phone input already carry the number in their answers.
        for field in form.form_fields:
            if field.get("type") == "phone":
                value = submission.response_data.get(field["name"])
                if isinstance(value, str) and value.strip():
                    phone = value.strip()
                    break
    decided_at = as_utc(review.decided_at) if review.decided_at else None
    if workspace_role(user) == "af":
        can_decide = review.af_status == "pending" and review.decided_by_id != user.id
    else:
        can_decide = review.hr_status == "pending" and review.af_decided_by_id != user.id
    return ReviewRead(
        submission_id=submission.id,
        form_title=form.title,
        form_version=form.version,
        submitted_at=as_utc(submission.submitted_at),
        respondent_name=name or None,
        respondent_email=submission.respondent_email,
        respondent_phone=phone,
        status=review.status,
        decided_at=decided_at,
        approved_at=decided_at if review.status == "approved" else None,
        hr_status=review.hr_status,
        af_status=review.af_status,
        hr_decided_at=as_utc(review.hr_decided_at) if review.hr_decided_at else None,
        af_decided_at=as_utc(review.af_decided_at) if review.af_decided_at else None,
        can_decide=review.status == "pending" and can_decide,
    )


async def assigned_review(
    submission_id: str, user: HRUser, db: AsyncSession
) -> tuple[SubmissionReview, FormSubmission, Form]:
    row = (
        await db.execute(
            assigned_reviews(user)
            .options(undefer(FormSubmission.signature_image))
            .where(SubmissionReview.submission_id == submission_id)
        )
    ).one_or_none()
    if row is None:
        raise HTTPException(status_code=404, detail="This review is not available.")
    review, submission, form = row
    return review, submission, form


@router.get("", response_model=list[ReviewRead])
async def list_reviews(
    user: HRUser = Depends(require_workspace_access),
    db: AsyncSession = Depends(get_db),
) -> list[ReviewRead]:
    rows = await db.execute(assigned_reviews(user).order_by(FormSubmission.submitted_at.desc()))
    return [review_read(review, submission, form, user) for review, submission, form in rows]


@router.get("/{submission_id}", response_model=ReviewDetail)
async def read_review(
    submission_id: str,
    response: Response,
    user: HRUser = Depends(require_workspace_access),
    db: AsyncSession = Depends(get_db),
) -> ReviewDetail:
    review, submission, form = await assigned_review(submission_id, user, db)
    response.headers["Cache-Control"] = "no-store"
    return ReviewDetail(
        **review_read(review, submission, form, user).model_dump(),
        fields=visible_form_fields(form.form_fields, submission.response_data),
        responses=submission.response_data,
        signature_png=encode_signature_png(submission.signature_image),
    )


@router.get("/{submission_id}/pdf", response_class=Response, responses={200: {"content": {"application/pdf": {}}}})
async def download_review_pdf(
    submission_id: str,
    user: HRUser = Depends(require_workspace_access),
    db: AsyncSession = Depends(get_db),
) -> Response:
    _, submission, form = await assigned_review(submission_id, user, db)
    labels = {field["name"]: field["label"] for field in form.form_fields}
    answers = submission.response_data
    payload = {
        "title": form.title,
        "fields": [
            {"label": labels.get(name, name), "value": answers[name]}
            for name in dict.fromkeys([*labels, *answers])
            if name in answers
        ],
    }
    if submission.signature_image:
        payload["signature_png"] = encode_signature_png(submission.signature_image)
    try:
        async with httpx.AsyncClient(timeout=20.0) as client:
            generated = await client.post(f"{PDF_GENERATOR_URL}/api/pdf", json=payload)
            generated.raise_for_status()
    except httpx.HTTPError as exc:
        raise HTTPException(status_code=502, detail="Could not generate the PDF. Please try again.") from exc
    if not generated.content.startswith(b"%PDF-"):
        raise HTTPException(status_code=502, detail="The PDF service returned an invalid document.")

    filename = quote(f"submission-{submission.id}.pdf", safe="")
    return Response(
        generated.content,
        media_type="application/pdf",
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{filename}", "Cache-Control": "no-store"},
    )


@router.post("/{submission_id}/decision", response_model=ReviewRead)
async def decide_review(
    submission_id: str,
    payload: ReviewDecision,
    user: HRUser = Depends(require_workspace_access),
    db: AsyncSession = Depends(get_db),
) -> ReviewRead:
    review, submission, form = await assigned_review(submission_id, user, db)
    role = workspace_role(user)
    now = now_utc()
    if role == "af":
        stage_status = SubmissionReview.af_status
        other_author = SubmissionReview.decided_by_id
        other_approved = SubmissionReview.hr_status == "approved"
        values = {"af_status": payload.decision, "af_decided_at": now, "af_decided_by_id": user.id}
    else:
        stage_status = SubmissionReview.hr_status
        other_author = SubmissionReview.af_decided_by_id
        other_approved = or_(SubmissionReview.af_status == "approved", SubmissionReview.af_status.is_(None))
        values = {
            "hr_status": payload.decision, "hr_decided_at": now, "decided_by_id": user.id,
            "reviewer_email": user.email.lower(),
        }
    if payload.decision == "rejected":
        values.update(status="rejected", decided_at=now)
    else:
        values.update(
            status=case((other_approved, "approved"), else_="pending"),
            decided_at=case((other_approved, now), else_=None),
        )

    constraints = [
        SubmissionReview.submission_id == submission_id,
        SubmissionReview.status == "pending",
        review_assignment(user),
        stage_status == "pending",
        or_(other_author.is_(None), other_author != user.id),
    ]
    if role != "admin":
        constraints.append(select(HRUser.id).where(
            HRUser.id == user.id, HRUser.role == role, HRUser.access_status == "approved",
        ).exists())
    decision = await db.execute(
        update(SubmissionReview)
        .where(*constraints)
        .values(**values)
        .execution_options(synchronize_session=False)
    )
    if decision.rowcount != 1:
        raise HTTPException(status_code=409, detail="This reviewer cannot record another decision for this response.")
    await db.commit()
    await db.refresh(review)
    if payload.decision == "rejected" and submission.respondent_email:
        try:
            await send_review_rejection(submission.respondent_email)
        except (EmailConfigurationError, EmailDeliveryError):
            logger.warning("Could not send rejection notification for submission %s.", submission_id)
    return review_read(review, submission, form, user)
