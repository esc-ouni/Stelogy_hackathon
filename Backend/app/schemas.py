from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field, model_validator

FilterOperator = Literal["eq", "contains", "gt", "gte", "lt", "lte", "before", "after"]
StorageType = Literal["text", "number", "date", "boolean", "text_array"]
WorkspaceRole = Literal["hr", "af"]
ReviewState = Literal["pending", "approved", "rejected"]


class UserRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    email: EmailStr
    created_at: datetime
    role: Literal["admin", "hr", "af"]
    access_status: Literal["pending", "approved", "rejected"]


class HRAccessDecision(BaseModel):
    decision: Literal["approved", "rejected"]


class WorkspaceRoleUpdate(BaseModel):
    role: WorkspaceRole


class FieldVisibility(BaseModel):
    field: str = Field(pattern=r"^[a-z][a-z0-9_]*$", max_length=64)
    values: list[str] = Field(min_length=1)


class PublicFormField(BaseModel):
    name: str = Field(pattern=r"^[a-z][a-z0-9_]*$", max_length=64)
    label: str = Field(min_length=1, max_length=300)
    type: Literal["text", "textarea", "email", "phone", "number", "date", "select", "checkbox", "radio"]
    required: bool = False
    options: list[str] = Field(default_factory=list)
    placeholder: str | None = None
    visible_when: FieldVisibility | None = None


class FormField(PublicFormField):
    required_status: Literal["required", "optional", "undetermined"] | None = None
    requirement_basis: Literal["explicit", "inferred", "uncertain"] | None = None
    requirement_source: str | None = Field(default=None, max_length=1000)

    @model_validator(mode="after")
    def apply_required_status(self) -> "FormField":
        if self.required_status is not None:
            self.required = self.required_status == "required"
        return self


class FormContent(BaseModel):
    title: str = Field(min_length=1, max_length=300)
    description: str = Field(default="", max_length=2000)
    fields: list[FormField]

    @model_validator(mode="after")
    def field_names_are_unique(self) -> "FormContent":
        earlier_fields = {}
        for field in self.fields:
            if field.name in earlier_fields:
                raise ValueError("Form field names must be unique.")
            rule = field.visible_when
            if rule:
                controller = earlier_fields.get(rule.field)
                if controller is None or controller.type not in {"select", "radio", "checkbox"}:
                    raise ValueError(f"Visibility for '{field.label}' must use an earlier choice field.")
                options = controller.options or (["true"] if controller.type == "checkbox" else [])
                if any(not choice.strip() or choice not in options for choice in rule.values):
                    raise ValueError(f"Visibility for '{field.label}' must use options from '{controller.label}'.")
            earlier_fields[field.name] = field
        return self


class GeneratedForms(BaseModel):
    forms: list[FormContent] = Field(min_length=1)


class FormDraftUpdate(FormContent):
    draft_revision: int = Field(ge=0)
    reviewer_email: EmailStr | None = None

    @model_validator(mode="after")
    def check_labels(self) -> "FormDraftUpdate":
        if not self.title.strip() or any(not field.label.strip() for field in self.fields):
            raise ValueError("The form title and field labels cannot be blank.")
        return self


class StorageFieldSchema(BaseModel):
    name: str = Field(pattern=r"^[a-z][a-z0-9_]*$", max_length=64)
    storage_type: StorageType
    filters: list[FilterOperator]

    @model_validator(mode="after")
    def filters_are_unique(self) -> "StorageFieldSchema":
        if len(self.filters) != len(set(self.filters)):
            raise ValueError("Storage filters must be unique.")
        return self


class FormStorageSchema(BaseModel):
    fields: list[StorageFieldSchema]

    @model_validator(mode="after")
    def field_names_are_unique(self) -> "FormStorageSchema":
        names = [field.name for field in self.fields]
        if len(names) != len(set(names)):
            raise ValueError("Storage field names must be unique.")
        return self


class SubmissionFilter(BaseModel):
    field: str = Field(pattern=r"^[a-z][a-z0-9_]*$", max_length=64)
    operator: FilterOperator
    value: str | int | float | bool | list[str]


class FormRead(BaseModel):
    id: str
    title: str
    description: str
    fields: list[FormField]
    status: Literal["pending_review", "approved"]
    created_at: datetime
    approved_at: datetime | None
    storage_schema: FormStorageSchema | None = None
    published_url: str | None = None
    submission_url: str | None = None
    version: int
    draft_revision: int
    previous_version_id: str | None
    next_version_id: str | None = None
    superseded: bool = False
    reviewer_email: EmailStr | None = None


class FormGenerationJobRead(BaseModel):
    id: str
    source_filename: str
    status: Literal["queued", "processing", "completed", "failed"]
    progress_steps: list[str] = Field(default_factory=list)
    form_id: str | None
    form_ids: list[str] = Field(default_factory=list)
    error: str | None
    created_at: datetime
    updated_at: datetime


class SubmissionCreate(BaseModel):
    responses: dict[str, object]
    signature_png: str | None = Field(default=None, max_length=1_000_000, repr=False)


class ReviewStatus(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    status: ReviewState
    decided_at: datetime | None
    hr_status: ReviewState | None = None
    af_status: ReviewState | None = None


class ReviewTracking(ReviewStatus):
    notification_status: Literal["pending", "sent", "failed"]


class SubmissionRead(BaseModel):
    id: str
    respondent_type: Literal["hr", "employer"]
    responses: dict[str, object]
    submitted_at: datetime
    respondent_email: EmailStr | None = None
    respondent_first_name: str | None = None
    respondent_last_name: str | None = None
    review: ReviewTracking | None = None


class SubmissionStatusRead(BaseModel):
    submitted_at: datetime
    review: ReviewStatus | None = None


class ReviewDecision(BaseModel):
    decision: Literal["approved", "rejected"]


class ReviewRead(ReviewStatus):
    submission_id: str
    form_title: str
    form_version: int
    submitted_at: datetime
    respondent_name: str | None = None
    respondent_email: str | None = None
    respondent_phone: str | None = None
    approved_at: datetime | None = None
    hr_decided_at: datetime | None = None
    af_decided_at: datetime | None = None
    can_decide: bool = False


class ReviewDetail(ReviewRead):
    fields: list[PublicFormField]
    responses: dict[str, object]
    signature_png: str | None = None


class EmailInvitationCreate(BaseModel):
    email: EmailStr


class EmailInvitationRead(BaseModel):
    id: str
    recipient_email: EmailStr
    first_name: str | None
    last_name: str | None
    status: Literal["sent", "in_progress", "submitted"]
    created_at: datetime
    review_submission_id: str | None = None


class PublicInvitationRead(BaseModel):
    form_title: str
    recipient_hint: str
    verify_after_fill: bool = False
    submitted: bool = False


class InvitationCodeVerify(BaseModel):
    code: str = Field(pattern=r"^[0-9]{8}$")


class RespondentProfileCreate(BaseModel):
    first_name: str = Field(min_length=1, max_length=100)
    last_name: str = Field(min_length=1, max_length=100)


class InvitedResponseDraft(SubmissionCreate, RespondentProfileCreate):
    phone: str | None = Field(default=None, max_length=40)

    @model_validator(mode="after")
    def normalize_names(self) -> "InvitedResponseDraft":
        self.first_name = self.first_name.strip()
        self.last_name = self.last_name.strip()
        if not self.first_name or not self.last_name:
            raise ValueError("Enter your first and last name.")
        self.phone = (self.phone or "").strip() or None
        return self


class InvitedResponseCompletion(BaseModel):
    draft: InvitedResponseDraft
    code: str = Field(pattern=r"^[0-9]{8}$")


class InvitedResponseReceipt(SubmissionStatusRead):
    submission_id: str
    session_token: str


class InvitationSessionRead(BaseModel):
    session_token: str
    profile_required: bool
    submitted: bool = False


class PublicFormRead(BaseModel):
    title: str
    description: str
    fields: list[PublicFormField]
    submission_url: str


class PublishedFormSummary(BaseModel):
    id: str
    title: str
    version: int
    url: str


class PublishedFormRead(PublicFormRead):
    version: int
    invitations_url: str


class MySubmissionRead(BaseModel):
    id: str
    form_title: str
    form_version: int
    submitted_at: datetime
    review: ReviewStatus | None = None
