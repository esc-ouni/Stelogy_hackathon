import hashlib
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Any
from uuid import UUID

from sqlalchemy import (
    Boolean,
    Column,
    Date,
    DateTime,
    Index,
    JSON,
    MetaData,
    Numeric,
    String,
    Table,
    Text,
    and_,
    func,
    insert,
    select,
)
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Form, FormSubmission
from app.schemas import FormStorageSchema, StorageFieldSchema

FILTERS_BY_TYPE = {
    "text": {"eq", "contains"},
    "number": {"eq", "gt", "gte", "lt", "lte"},
    "date": {"eq", "gt", "gte", "lt", "lte", "before", "after"},
    "boolean": {"eq"},
    "text_array": {"contains"},
}


def form_response_column_name(field_name: str) -> str:
    suffix = hashlib.sha256(field_name.encode()).hexdigest()[:32]
    return f"field_{suffix}"


def expected_storage_type(field: dict[str, Any]) -> str:
    field_type = field["type"]
    if field_type == "number":
        return "number"
    if field_type == "date":
        return "date"
    if field_type == "checkbox":
        return "text_array" if field.get("options") else "boolean"
    return "text"


def validate_form_storage_schema(
    form_fields: list[dict[str, Any]],
    storage_schema: FormStorageSchema,
) -> None:
    original_fields = {field["name"]: field for field in form_fields}
    schema_fields = {field.name: field for field in storage_schema.fields}
    if original_fields.keys() != schema_fields.keys():
        raise ValueError("The storage schema must include every form field exactly once.")

    for name, field in schema_fields.items():
        original_field = original_fields[name]
        expected_type = expected_storage_type(original_field)
        if field.storage_type != expected_type:
            raise ValueError(f"Storage type for field '{name}' does not match its form field type.")
        if not field.filters:
            raise ValueError(f"Field '{name}' must have at least one supported filter.")
        if set(field.filters) - FILTERS_BY_TYPE[field.storage_type]:
            raise ValueError(f"Field '{name}' has an unsupported filter.")
        if original_field["type"] in {"select", "radio"}:
            required_filters = {"eq"}
        elif original_field["type"] == "checkbox" and original_field.get("options"):
            required_filters = {"contains"}
        elif field.storage_type == "number":
            required_filters = {"gte", "lte"}
        elif field.storage_type == "date":
            required_filters = {"gte", "lte"}
        elif field.storage_type == "boolean":
            required_filters = {"eq"}
        else:
            required_filters = {"contains"}
        if not required_filters.issubset(field.filters):
            raise ValueError(f"Field '{name}' is missing required filters.")


def form_response_table_name(form_id: str) -> str:
    return f"form_responses_{UUID(form_id).hex}"


def form_response_table(
    form_id: str,
    storage_schema: FormStorageSchema,
) -> Table:
    table_name = form_response_table_name(form_id)
    metadata = MetaData()
    columns = [
        Column("submission_id", String(36), primary_key=True),
        Column("respondent_type", String(16), nullable=False),
        Column("submitted_at", DateTime(timezone=True), nullable=False),
    ]
    type_map = {
        "text": Text,
        "number": Numeric,
        "date": Date,
        "boolean": Boolean,
        "text_array": JSON,
    }

    for field in storage_schema.fields:
        column_name = form_response_column_name(field.name)
        column_type = type_map[field.storage_type]
        columns.append(Column(column_name, column_type(), nullable=True))
    table = Table(table_name, metadata, *columns)
    for field in storage_schema.fields:
        if field.storage_type in {"text", "number", "date"}:
            column_name = form_response_column_name(field.name)
            index_name = "ix_" + hashlib.sha256(
                f"{table_name}:{column_name}".encode()
            ).hexdigest()[:24]
            Index(index_name, table.c[column_name])
    return table


def coerce_storage_value(field: StorageFieldSchema, value: object) -> object:
    if value is None or value == "":
        return None

    if field.storage_type == "text":
        if not isinstance(value, str):
            raise ValueError(f"Field '{field.name}' must contain text.")
        return value

    if field.storage_type == "number":
        if isinstance(value, bool):
            raise ValueError(f"Field '{field.name}' must contain a number.")
        try:
            number = Decimal(str(value))
        except (InvalidOperation, ValueError) as exc:
            raise ValueError(f"Field '{field.name}' must contain a number.") from exc
        if not number.is_finite():
            raise ValueError(f"Field '{field.name}' must contain a finite number.")
        return number

    if field.storage_type == "date":
        if isinstance(value, datetime):
            return value.date()
        if isinstance(value, date):
            return value
        if isinstance(value, str):
            try:
                return date.fromisoformat(value)
            except ValueError as exc:
                raise ValueError(f"Field '{field.name}' must contain a date in YYYY-MM-DD format.") from exc
        raise ValueError(f"Field '{field.name}' must contain a date in YYYY-MM-DD format.")

    if field.storage_type == "boolean":
        if isinstance(value, bool):
            return value
        if isinstance(value, str) and value.lower() in {"true", "false"}:
            return value.lower() == "true"
        raise ValueError(f"Field '{field.name}' must contain true or false.")

    if field.storage_type == "text_array":
        if not isinstance(value, list) or any(not isinstance(item, str) for item in value):
            raise ValueError(f"Field '{field.name}' must contain a list of text values.")
        return value

    raise ValueError(f"Field '{field.name}' has an unsupported storage type.")


def form_response_values(
    form: Form,
    storage_schema: FormStorageSchema,
    responses: dict[str, object],
) -> dict[str, object]:
    form_fields = {field["name"]: field for field in form.form_fields}
    values: dict[str, object] = {}
    for storage_field in storage_schema.fields:
        value = coerce_storage_value(storage_field, responses.get(storage_field.name))
        form_field = form_fields[storage_field.name]
        options = form_field.get("options") or []
        if value is not None and options:
            submitted_options = value if isinstance(value, list) else [value]
            if any(option not in options for option in submitted_options):
                raise ValueError(f"Field '{storage_field.name}' contains an unknown option.")
        values[form_response_column_name(storage_field.name)] = value
    return values


async def create_form_response_table(
    db: AsyncSession,
    form_id: str,
    storage_schema: FormStorageSchema,
) -> None:
    table = form_response_table(form_id, storage_schema)
    connection = await db.connection()
    await connection.run_sync(lambda sync_connection: table.create(sync_connection, checkfirst=True))


async def persist_form_response(
    db: AsyncSession,
    form: Form,
    submission: FormSubmission,
) -> None:
    if form.storage_schema is None:
        return
    storage_schema = FormStorageSchema.model_validate(form.storage_schema)
    validate_form_storage_schema(form.form_fields, storage_schema)
    table = form_response_table(form.id, storage_schema)
    values = {
        "submission_id": submission.id,
        "respondent_type": submission.respondent_type,
        "submitted_at": submission.submitted_at,
    }
    values.update(form_response_values(form, storage_schema, submission.response_data))
    await db.execute(insert(table).values(**values))


def submission_filter_expression(
    table: Table,
    storage_field: StorageFieldSchema,
    operator: str,
    value: object,
):
    if operator not in storage_field.filters:
        raise ValueError(f"Filter '{operator}' is not allowed for field '{storage_field.name}'.")

    normalized_value = coerce_storage_value(storage_field, value)
    if normalized_value is None or normalized_value == []:
        raise ValueError("Filter values cannot be empty.")

    column = table.c[form_response_column_name(storage_field.name)]
    if operator == "eq":
        return column == normalized_value
    if operator == "contains" and storage_field.storage_type == "text":
        return column.contains(normalized_value, autoescape=True)
    if operator == "contains" and storage_field.storage_type == "text_array":
        if not isinstance(normalized_value, list):
            raise ValueError(f"Field '{storage_field.name}' must contain a list of text values.")
        conditions = []
        for index, item in enumerate(normalized_value):
            elements = (
                func.json_each(column)
                .table_valued("key", "value")
                .alias(f"json_element_{index}")
            )
            conditions.append(
                select(1)
                .select_from(elements)
                .where(elements.c.value == item)
                .exists()
            )
        return and_(*conditions)
    if operator in {"gt", "after"}:
        return column > normalized_value
    if operator == "gte":
        return column >= normalized_value
    if operator in {"lt", "before"}:
        return column < normalized_value
    if operator == "lte":
        return column <= normalized_value
    raise ValueError(f"Filter '{operator}' is not supported.")
