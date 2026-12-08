from datetime import date
from decimal import Decimal, InvalidOperation

from fastapi import HTTPException
from pydantic import EmailStr, TypeAdapter, ValidationError

from app.localization import translate

email_adapter = TypeAdapter(EmailStr)
CHOICE_TYPES = {"select", "radio", "checkbox"}


def visible_fields(fields, responses):
    visible = {}
    for field in fields:
        condition = field.get("visible_when")
        if condition:
            answer = responses.get(condition["field"])
            expected = condition["equals"]
            matches = expected in answer if isinstance(answer, list) else type(answer) is type(expected) and answer == expected
            if condition["field"] not in visible or not matches:
                continue
        visible[field["name"]] = field
    return visible


def responses_with_defaults(fields, responses):
    values = {field["name"]: field["default_value"] for field in fields if field.get("default_value") is not None}
    values.update(responses)
    visible = visible_fields(fields, values)
    return {name: value for name, value in values.items() if name in responses or name in visible}


def valid_answer(field, value):
    kind = field["type"]
    options = field.get("options", [])
    if kind == "table":
        return isinstance(value, list) and all(
            isinstance(row, list) and len(row) == len(field["columns"])
            and all(isinstance(cell, str) for cell in row) for row in value
        ) and (not field.get("rows") or len(value) == len(field["rows"]))
    if kind == "checkbox":
        return (isinstance(value, list) and all(item in options for item in value)) if options else isinstance(value, bool)
    if kind in {"select", "radio"}:
        return isinstance(value, str) and value in options
    if kind in {"amount", "number"}:
        try:
            return Decimal(str(value)).is_finite()
        except InvalidOperation:
            return False
    if kind == "date":
        try:
            date.fromisoformat(value)
        except (ValueError, TypeError):
            return False
        return True
    if kind == "email":
        try:
            email_adapter.validate_python(value)
        except ValidationError:
            return False
        return True
    return isinstance(value, str)


def validate_template_fields(fields):
    if not fields or any(not field.get("requirement_confirmed") for field in fields):
        raise HTTPException(422, "Confirm whether each field is required or optional before publishing.")
    earlier = {}
    for field in fields:
        label = field["label"]
        kind = field["type"]
        options = field.get("options", [])
        if not label.strip():
            raise HTTPException(422, "Give each field a label.")
        if kind == "table" and not field.get("columns"):
            raise HTTPException(422, translate("Add column labels for {label}.", label=label))
        if kind in {"select", "radio"} and not options:
            raise HTTPException(422, translate("Add the available choices for {label}.", label=label))
        if kind in CHOICE_TYPES and options:
            if not field.get("choice_mode_confirmed"):
                raise HTTPException(422, translate("Confirm whether {label} accepts one choice or several.", label=label))
            if len(set(options)) != len(options) or any(not option.strip() for option in options):
                raise HTTPException(422, translate("Give {label} distinct, non-empty choices.", label=label))
        default = field.get("default_value")
        if default is not None and (kind in {"table", "attachment"} or not valid_answer(field, default)):
            raise HTTPException(422, translate("Set a valid preset value for {label}, or clear it.", label=label))
        condition = field.get("visible_when")
        if condition:
            controller = earlier.get(condition["field"])
            expected = condition["equals"]
            if controller is None or controller["type"] in {"table", "attachment"}:
                raise HTTPException(422, translate("The condition for {label} must use an earlier answer field.", label=label))
            if controller["type"] == "checkbox" and controller.get("options"):
                matches = expected in controller["options"]
            else:
                matches = expected != "" and valid_answer(controller, expected)
            if not matches:
                raise HTTPException(422, translate("Select a valid condition value for {label}.", label=label))
        earlier[field["name"]] = field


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
                raise HTTPException(422, translate("Upload the requested attachment for {label}.", label=label))
            continue
        empty = value is None or value == [] or (isinstance(value, str) and not value.strip())
        if empty:
            if field.get("required"):
                raise HTTPException(422, translate("Please answer {label}.", label=label))
            continue
        if not valid_answer(field, value) or (
            kind == "table" and field.get("required") and not any(cell.strip() for row in value for cell in row)
        ):
            raise HTTPException(422, translate("Check the answer for {label}.", label=label))
    if file_fields - {None, *(name for name, field in fields.items() if field["type"] == "attachment")}:
        raise HTTPException(422, "Remove attachments for fields hidden by your answers.")
