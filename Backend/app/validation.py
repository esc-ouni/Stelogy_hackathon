from datetime import date
from decimal import Decimal, InvalidOperation

from fastapi import HTTPException
from pydantic import EmailStr, TypeAdapter, ValidationError


def visible_fields(fields, responses):
    visible = {}
    for field in fields:
        condition = field.get("visible_when")
        if condition:
            answer = responses.get(condition["field"])
            matches = condition["equals"] in answer if isinstance(answer, list) else answer == condition["equals"]
            if condition["field"] not in visible or not matches:
                continue
        visible[field["name"]] = field
    return visible


def validate_submission(form, responses, attachments=()):
    fields = visible_fields(form.form_fields, responses)
    if responses.keys() - fields.keys():
        raise HTTPException(422, "Remove unknown or hidden answers.")
    file_fields = {attachment["field_name"] for attachment in attachments}
    for name, field in fields.items():
        value = responses.get(name)
        kind = field["type"]
        label = field["label"]
        if kind == "attachment":
            if value is not None or (field["required"] and name not in file_fields):
                raise HTTPException(422, f"Upload the requested attachment for {label}.")
            continue
        empty = value is None or value == [] or (isinstance(value, str) and not value.strip())
        if empty:
            if field.get("required"):
                raise HTTPException(422, f"Please answer {label}.")
            continue
        options = field.get("options", [])
        valid = True
        if kind == "table":
            valid = isinstance(value, list) and all(
                isinstance(row, list) and len(row) == len(field["columns"])
                and all(isinstance(cell, str) for cell in row) for row in value
            ) and (not field.get("rows") or len(value) == len(field["rows"]))
            if valid and field.get("required"):
                valid = any(cell.strip() for row in value for cell in row)
        elif kind == "checkbox":
            valid = (isinstance(value, list) and all(item in options for item in value)) if options else isinstance(value, bool)
        elif kind in {"select", "radio"}:
            valid = isinstance(value, str) and value in options
        elif kind in {"amount", "number"}:
            try:
                valid = Decimal(str(value)).is_finite()
            except InvalidOperation:
                valid = False
        elif kind == "date":
            try:
                date.fromisoformat(value)
            except (ValueError, TypeError):
                valid = False
        elif kind == "email":
            try:
                TypeAdapter(EmailStr).validate_python(value)
            except ValidationError:
                valid = False
        else:
            valid = isinstance(value, str)
        if not valid:
            raise HTTPException(422, f"Check the answer for {label}.")
    if file_fields - {None, *(name for name, field in fields.items() if field["type"] == "attachment")}:
        raise HTTPException(422, "Remove attachments for fields hidden by your answers.")
