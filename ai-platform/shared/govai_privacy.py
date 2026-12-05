"""Shared outbound masking; never retain a reversible identifier mapping."""

import re
import unicodedata

# Bound work and nesting. Unsupported payloads fail closed before provider calls.
# These are detection rules, not proof of document validity or complete PII detection.

MAX_TEXT_LENGTH = 1_048_576
MAX_DEPTH = 16
SEPARATOR = r"[ \t\u00a0\u200b\u200c\u200d().\-]{0,3}"
LABEL_GAP = r"[ \t\r\n]{0,8}"
LEFT = r"(?<![A-Za-z0-9])"
RIGHT = r"(?![A-Za-z0-9])"

# Explicit JSON metadata labels provide a stronger hint than digit shape alone.
# Do not change general settings such as email_enabled or unrelated fee values.
IDENTIFIER_FIELDS = {
    "nic": "[NIC]",
    "nic_number": "[NIC]",
    "national_id": "[NIC]",
    "passport": "[PASSPORT]",
    "passport_number": "[PASSPORT]",
    "phone": "[PHONE]",
    "phone_number": "[PHONE]",
    "telephone": "[PHONE]",
    "mobile": "[PHONE]",
    "mobile_number": "[PHONE]",
    "email": "[EMAIL]",
    "email_address": "[EMAIL]",
}


def digits(count):
    """A fixed number of digits, with common separators between them."""
    return rf"[0-9](?:{SEPARATOR}[0-9]){{{count - 1}}}"


# Find whole identifiers before replacing anything. Email wins overlapping matches;
# NICs win over a phone-like substring. Original offsets remain valid throughout.

EMAIL = re.compile(
    r"[^\s@<>()[\]{},;:\\/!?\"=]{1,64}"
    r"[ \t]*@[ \t]*[^\s@<>()[\]{},;:\\/!?\"=]{1,190}"
    r"[ \t]*\.[ \t]*[^\s@<>()[\]{},;:.\\/!?\"=]{2,63}"
)
OLD_NIC = re.compile(LEFT + digits(9) + SEPARATOR + r"[VvXx]" + RIGHT)
NEW_NIC = re.compile(
    LEFT + rf"(?:1{SEPARATOR}9|2{SEPARATOR}0)" + SEPARATOR + digits(10) + RIGHT
)
PASSPORT = re.compile(LEFT + r"[A-Za-z]" + SEPARATOR + digits(7) + RIGHT)
LABELED_PASSPORT = re.compile(
    rf"(?:passport|ගමන්{LABEL_GAP}බලපත්‍ර|கடவுச்சீட்டு)"
    + LABEL_GAP
    + rf"(?:(?:number|no)\.?{LABEL_GAP})?[:#=]?{LABEL_GAP}"
    + r"(?P<identifier>[A-Za-z0-9]{6,12})"
    + RIGHT,
    re.IGNORECASE,
)
PHONE_END = r"(?:[ \t]*(?:ext\.?|x|#)[ \t]*[0-9]{1,6})?" + RIGHT
LOCAL_PHONE = re.compile(
    LEFT + r"\(?0" + SEPARATOR + r"[1-9]" + SEPARATOR + digits(8) + PHONE_END,
    re.IGNORECASE,
)
COUNTRY_PHONE = re.compile(
    LEFT + r"94" + SEPARATOR + digits(9) + PHONE_END, re.IGNORECASE
)
INTERNATIONAL_PHONE = re.compile(
    LEFT + r"(?:\+|00)[1-9](?:[ ()\t.\-]{0,3}[0-9]){6,14}" + PHONE_END,
    re.IGNORECASE,
)
RULES = (
    (EMAIL, "[EMAIL]"),
    (OLD_NIC, "[NIC]"),
    (NEW_NIC, "[NIC]"),
    (LABELED_PASSPORT, "[PASSPORT]"),
    (PASSPORT, "[PASSPORT]"),
    (LOCAL_PHONE, "[PHONE]"),
    (COUNTRY_PHONE, "[PHONE]"),
    (INTERNATIONAL_PHONE, "[PHONE]"),
)


class MaskingError(ValueError):
    """A fixed failure message that never includes the rejected input."""

    def __init__(self):
        super().__init__("Unsupported or oversized external AI payload")


# Public API: preserve the original text outside matches, including local scripts.
# There is deliberately no unmask function and no retained original-value lookup.


def mask_text(text):
    if not isinstance(text, str) or len(text) > MAX_TEXT_LENGTH:
        raise MaskingError()

    normalized = "".join(normalize_character(character) for character in text)
    # Inspect normalized text so full-width email separators are not overlooked.
    # Avoid repeated regex scans of long ordinary words and local-script text.
    if "@" not in normalized and not any(c in "0123456789" for c in normalized):
        return text
    matches = []
    for priority, (pattern, placeholder) in enumerate(RULES):
        for match in pattern.finditer(normalized):
            if "identifier" in pattern.groupindex:
                if not any(character.isdigit() for character in match["identifier"]):
                    continue
                start, end = match.span("identifier")
            else:
                start, end = match.span()
            matches.append((start, priority, -end, end, placeholder))

    matches.sort()
    cursor = 0
    parts = []
    for start, _, _, end, placeholder in matches:
        if start < cursor:
            continue
        parts.extend((text[cursor:start], placeholder))
        cursor = end
    parts.append(text[cursor:])
    return "".join(parts)


def mask_data(value, depth=0):
    """Copy JSON-shaped prompt metadata/content without mutating stored originals."""
    if depth > MAX_DEPTH:
        raise MaskingError()
    if isinstance(value, str):
        return mask_text(value)
    if value is None or isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        cleaned = mask_text(str(value))
        return cleaned if cleaned != str(value) else value
    if isinstance(value, (list, tuple)):
        return [mask_data(item, depth + 1) for item in value]
    if isinstance(value, dict) and all(isinstance(key, str) for key in value):
        cleaned = {}
        for key, item in value.items():
            safe_key = mask_text(key)
            if safe_key in cleaned:
                raise MaskingError()
            field = re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", key)
            field = field.casefold().replace("-", "_").replace(" ", "_")
            if field in IDENTIFIER_FIELDS and item is not None:
                cleaned[safe_key] = IDENTIFIER_FIELDS[field]
            else:
                cleaned[safe_key] = mask_data(item, depth + 1)
        return cleaned
    raise MaskingError()


# Character normalization is one-to-one so each matched offset still points into
# the original text. Unicode decimal digits and full-width Latin forms are covered.


def normalize_character(character):
    if character.isdecimal():
        return str(unicodedata.decimal(character))
    if character in "\u2010\u2011\u2012\u2013\u2014\u2212":
        return "-"
    normalized = unicodedata.normalize("NFKC", character)
    return normalized if len(normalized) == 1 else character
