import re
import unicodedata


def source_title(source: str, fallback: str = "Word form") -> str:
    for line in source.splitlines():
        if line.startswith(("[Heading", "[Title", "[Paragraph] ")) and "] " in line:
            title = line.split("] ", 1)[1].strip()
            if title:
                return title[:300]
    return fallback[:300]


def unique_field_name(label: str, used: set[str]) -> str:
    ascii_text = unicodedata.normalize("NFKD", label).encode("ascii", "ignore").decode()
    base = re.sub(r"[^a-z0-9]+", "_", ascii_text.lower()).strip("_")[:56] or "field"
    if not base[0].isalpha():
        base = f"field_{base}"
    name = base
    number = 2
    while name in used:
        name = f"{base}_{number}"
        number += 1
    used.add(name)
    return name


def candidate_fields(source: str) -> list[dict]:
    fields = []
    used_names = set()
    rows = re.findall(r"^Row \d+: (.*?)(?=^Row \d+:|^\[|\Z)", source, re.MULTILINE | re.DOTALL)
    for row in rows:
        cells = re.split(r" \| Cell \d+: ?", re.sub(r"^Cell \d+: ?", "", row))
        for label_cell, answer in zip(cells, cells[1:]):
            options_marker = "[Word checkbox states in order:"
            if answer.strip() and options_marker not in answer:
                continue
            quote = label_cell.strip().split("\n", 1)[0].strip()
            label = quote.rstrip(" :")
            if not label or len(label) > 160 or re.match(r"(?i)^(signature|validation|avis du)\b", label):
                continue
            field = {"name": unique_field_name(label, used_names), "label": label, "type": "text",
                     "source": quote, "evidence": "inferred"}
            if options_marker in answer:
                choices = answer.partition(options_marker)[0].strip()
                if re.fullmatch(r"oui\s+non", choices, re.IGNORECASE):
                    field["type"] = "checkbox"
                else:
                    options = list(dict.fromkeys(part.strip() for part in re.split(r"\s{2,}", choices) if part.strip()))
                    if len(options) > 1:
                        field.update(type="checkbox", options=options)
            elif re.match(r"(?i)^date\b", label):
                field["type"] = "date"
            elif re.search(r"(?i)\b(salaire|rémunération|montant)\b", label):
                field["type"] = "amount"
            elif re.match(r"(?i)^(pj|pièce jointe)\b", label):
                field["type"] = "attachment"
            fields.append(field)
            if len(fields) >= 100:
                return fields
    return fields
