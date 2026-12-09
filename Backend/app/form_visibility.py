from typing import Any


def form_entry_fields(title: str, fields: list[dict[str, Any]]) -> list[dict[str, Any]]:
    # Older RH8 forms stored each section header as a checkbox, without its visibility rule.
    if title.strip().rstrip(" :").casefold() != "rh8 - formulaire de demande de modification de situation":
        return fields
    if any("visible_when" in field for field in fields):
        return fields

    labels = [field["label"].strip(" :").casefold() for field in fields]
    section_labels = ["evolution de salaire", "fonctions", "lieu de travail", "télétravail"]
    closing_label = "date du changement"
    if any(labels.count(label) != 1 for label in [*section_labels, closing_label]):
        return fields
    starts = [labels.index(label) for label in section_labels]
    ends = [*starts[1:], labels.index(closing_label)]
    controllers = [fields[start] for start in starts]
    if any(
        end <= start + 1 or field["type"] != "checkbox" or len(field.get("options") or []) > 1
        for start, end, field in zip(starts, ends, controllers, strict=True)
    ):
        return fields

    result = [*fields[:starts[0]], *controllers]
    for start, end, controller in zip(starts, ends, controllers, strict=True):
        trigger = controller.get("options") or ["true"]
        rule = {"field": controller["name"], "values": trigger}
        result.extend({**field, "visible_when": rule} for field in fields[start + 1:end])
    return [*result, *fields[ends[-1]:]]


def visible_form_fields(fields: list[dict[str, Any]], responses: dict[str, Any]) -> list[dict[str, Any]]:
    visible = []
    visible_names = set()
    for field in fields:
        rule = field.get("visible_when")
        if rule:
            controller = rule["field"]
            answer = responses.get(controller)
            if answer is True:
                answer = "true"
            choices = answer if isinstance(answer, list) else [answer]
            if controller not in visible_names or not any(choice in rule["values"] for choice in choices):
                continue
        visible.append(field)
        visible_names.add(field["name"])
    return visible
