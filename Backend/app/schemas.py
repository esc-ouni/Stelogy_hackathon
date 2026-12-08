from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field, model_validator

FilterOperator = Literal["eq", "contains", "gt", "gte", "lt", "lte", "before", "after"]
StorageType = Literal["text", "number", "date", "boolean", "text_array"]


class UserRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    email: EmailStr
    created_at: datetime


class FormField(BaseModel):
    name: str = Field(pattern=r"^[a-z][a-z0-9_]*$", max_length=64)
    label: str = Field(min_length=1, max_length=300)
    type: Literal["text", "textarea", "email", "phone", "number", "date", "select", "checkbox", "radio"]
    required: bool = False
    options: list[str] = Field(default_factory=list)
    placeholder: str | None = None


class FormContent(BaseModel):
    title: str = Field(min_length=1, max_length=300)
    description: str = Field(default="", max_length=2000)
    fields: list[FormField]

    @model_validator(mode="after")
    def field_names_are_unique(self) -> "FormContent":
        names = [field.name for field in self.fields]
        if len(names) != len(set(names)):
            raise ValueError("Form field names must be unique.")
        return self


class GeneratedForms(BaseModel):
    forms: list[FormContent] = Field(min_length=1)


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


class FormGenerationJobRead(BaseModel):
    id: str
    source_filename: str
    status: Literal["queued", "processing", "completed", "failed"]
    form_id: str | None
    form_ids: list[str] = Field(default_factory=list)
    error: str | None
    created_at: datetime
    updated_at: datetime


class SubmissionCreate(BaseModel):
    responses: dict[str, object]


class SubmissionRead(BaseModel):
    id: str
    respondent_type: Literal["hr", "employer"]
    responses: dict[str, object]
    submitted_at: datetime
    respondent_email: EmailStr | None = None
    respondent_first_name: str | None = None
    respondent_last_name: str | None = None


class EmailInvitationCreate(BaseModel):
    email: EmailStr


class EmailInvitationRead(BaseModel):
    id: str
    recipient_email: EmailStr
    first_name: str | None
    last_name: str | None
    status: Literal["sent", "in_progress", "submitted"]
    created_at: datetime


class PublicInvitationRead(BaseModel):
    form_title: str
    recipient_hint: str


class InvitationCodeVerify(BaseModel):
    code: str = Field(pattern=r"^[0-9]{8}$")


class RespondentProfileCreate(BaseModel):
    first_name: str = Field(min_length=1, max_length=100)
    last_name: str = Field(min_length=1, max_length=100)


class InvitationSessionRead(BaseModel):
    session_token: str
    profile_required: bool


class PublicFormRead(BaseModel):
    title: str
    description: str
    fields: list[FormField]
