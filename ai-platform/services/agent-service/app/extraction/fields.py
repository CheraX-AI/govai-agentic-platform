"""Parse explicit English labels; missing or conflicting values are never guessed."""

import re
from datetime import date, datetime

from app.extraction.models import CandidateField

# This provisional parser supports a labelled synthetic layout, not every NIC.
# Evaluation against Member 4's reviewed samples must precede a layout decision.

LABEL = re.compile(
    r"^(full name|name|nic number|nic no\.?|nic|date of birth|dob|address)"
    r"\s*[:=]\s*(.*)$",
    re.IGNORECASE,
)
KEYS = {
    "full name": "full_name",
    "name": "full_name",
    "nic number": "nic_number",
    "nic no": "nic_number",
    "nic": "nic_number",
    "date of birth": "date_of_birth",
    "dob": "date_of_birth",
    "address": "address",
}
FIELDS = ("full_name", "nic_number", "date_of_birth", "address")
NIC = re.compile(r"(?:[0-9]{9}[VX]|[0-9]{12})", re.IGNORECASE)
NAME = re.compile(r"[A-Za-z][A-Za-z .'-]{1,149}")


def normalize_value(key, value):
    """Validate format only; valid format does not establish document authenticity."""

    value = " ".join(value.split())
    if not value or len(value) > 500:
        return None
    if key == "nic_number":
        value = re.sub(r"[ -]", "", value).upper()
        return value if NIC.fullmatch(value) else None
    if key == "date_of_birth":
        for pattern in ("%Y-%m-%d", "%d/%m/%Y"):
            try:
                born = datetime.strptime(value, pattern).date()
            except ValueError:
                continue
            if date(1900, 1, 1) <= born <= date.today():
                return born.isoformat()
        return None
    if key == "full_name":
        return value if NAME.fullmatch(value) else None
    if any(character in value for character in "<>\x00"):
        return None
    return value


def parse_fields(pages):
    values = {key: [] for key in FIELDS}
    for page in pages:
        lines = list(page.lines)
        for index, line in enumerate(lines):
            match = LABEL.fullmatch(line.text.strip())
            if not match:
                continue
            key = KEYS[match[1].lower().rstrip(".")]
            raw = match[2].strip()
            sources = [line]

            # A label may put its value on the next line. Addresses can continue
            # for at most three more lines, stopping at the next explicit label.

            if (
                not raw
                and index + 1 < len(lines)
                and not LABEL.fullmatch(lines[index + 1].text)
            ):
                raw = lines[index + 1].text
                sources.append(lines[index + 1])
            if key == "address":
                start = index + len(sources)
                for following in lines[start : start + 3]:
                    if LABEL.fullmatch(following.text) or not following.text.strip():
                        break
                    raw += " " + following.text
                    sources.append(following)
            values[key].append((normalize_value(key, raw), sources))

    fields = {}
    for key, occurrences in values.items():
        valid = {value for value, _ in occurrences if value is not None}
        flags = []
        if not occurrences:
            flags.append("missing_field")
        if occurrences and any(value is None for value, _ in occurrences):
            flags.append("invalid_field")
        if len(valid) > 1:
            flags.append("conflicting_values")

        # A conflict or invalid duplicate requires review instead of silently
        # choosing the first value from the front/back documents.

        value = next(iter(valid)) if len(valid) == 1 and not flags else None
        sources = [line for _, lines in occurrences for line in lines]
        fields[key] = CandidateField(
            value,
            tuple(line.page for line in sources),
            tuple(line.line for line in sources),
            tuple(flags),
        )
    return fields
