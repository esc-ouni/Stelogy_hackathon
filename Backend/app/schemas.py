from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field, model_validator

class UserRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    email: EmailStr
    created_at: datetime
    roles: list[str]


class FieldCondition(BaseModel):
    field: str
    equals: str | bool


class RuleEvidence(BaseModel):
    evidence: Literal["explicit", "inferred", "uncertain"] = "uncertain"
    source: str = ""


class FormField(BaseModel):
    name: str = Field(pattern=r"^[a-z][a-z0-9_]*$", max_length=64)
    label: str = Field(min_length=1, max_length=300)
    type: Literal["text", "textarea", "email", "phone", "number", "date", "select", "checkbox", "radio", "amount", "table", "attachment"]
    required: bool = False
    section: str = ""
    source: str = ""
    evidence: Literal["explicit", "inferred", "uncertain"] = "uncertain"
    requirement: Literal["required", "optional", "undetermined"] = "undetermined"
    requirement_evidence: RuleEvidence | None = None
    visibility_evidence: RuleEvidence | None = None
    choice_evidence: RuleEvidence | None = None
    columns: list[str] = Field(default_factory=list, max_length=50)
    rows: list[str] = Field(default_factory=list, max_length=200)
    requirement_confirmed: bool = False
    choice_mode_confirmed: bool = False
    visible_when: FieldCondition | None = None
    default_value: str | bool | list[str] | None = None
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


class SignerProposal(BaseModel):
    role: str = ""
    name: str = ""
    email: str = ""
    evidence: Literal["explicit", "inferred", "uncertain"] = "uncertain"
    source: str = ""
    order_evidence: RuleEvidence | None = None


class GeneratedForm(FormContent):
    signers: list[SignerProposal] = Field(default_factory=list)
    validator: SignerProposal | None = None
    analysis_warning: str | None = None


class GeneratedForms(BaseModel):
    forms: list[GeneratedForm] = Field(min_length=1)


class FormGenerationJobRead(BaseModel):
    id: str
    source_filename: str
    model_id: str | None = None
    status: Literal["queued", "processing", "completed", "failed"]
    form_id: str | None
    form_ids: list[str] = Field(default_factory=list)
    error: str | None
    created_at: datetime
    updated_at: datetime


class GenerationModelsRead(BaseModel):
    default_model: str | None = None
    models: list[str] = Field(default_factory=list)


class SubmissionCreate(BaseModel):
    responses: dict[str, object]
