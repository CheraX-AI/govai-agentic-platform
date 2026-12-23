"""The fields each document type yields and the printed labels that name them."""

import re
import unicodedata
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.agents.extraction_agent.schemas import (
    FIELD_NAME_PATTERN,
    MAX_OCR_TEXT_LENGTH,
    LabelMatch,
    RawValue,
)

FieldKind = Literal["nic", "name", "date", "gender", "place", "address", "code"]

# The address spec becomes these two candidate fields
ADDRESS_OUTPUTS = ("address_line_1", "address_line_2")
ADDRESS_MAX_LINES = 3
VALUE_MAX_LINES = 1
APOSTROPHES = "'\u2019\u2018`"
LABEL_SEPARATORS = " :;.,-/|"

# An English word this long before a label means the line is content, e.g. "Colombo District";
# shorter runs are numbering or the noise English OCR makes of Sinhala and Tamil labels
CONTENT_WORD = re.compile(r"[A-Za-z]{4,}")

# Text after a label is its value only with a token this long, so OCR noise is not taken as a value
VALUE_TOKEN = re.compile(r"[A-Za-z0-9]{3,}")
GENDER_VALUE = re.compile(r"(m|f|male|female)(?![A-Za-z])", re.IGNORECASE)

# "Name of the Registrar" is another label, not "Name" with a value
LABEL_CONTINUATIONS = ("of",)

NIC_LABELS = {
    "nic_number": ("nic no", "nic number", "national identity card no", "national identity card number",
                   "identity card no", "identity card number", "id card no", "id card number", "id no", "id number"),
    "full_name": ("name", "full name", "name in full"),
    "date_of_birth": ("date of birth", "dob", "d o b", "birth date"),
    "gender": ("sex", "gender"),
    "place_of_birth": ("place of birth",),
    "address": ("address", "permanent address", "residential address"),
    "date_of_issue": ("date of issue", "issue date", "issued date"),
}

BIRTH_CERTIFICATE_LABELS = {
    "full_name": ("name", "full name", "name of child", "name of the child", "childs name"),
    "date_of_birth": ("date of birth", "dob", "d o b", "birth date"),
    "gender": ("sex", "gender"),
    "place_of_birth": ("place of birth",),
    "father_full_name": ("father", "fathers name", "fathers full name", "name of father", "name of the father",
                         "full name of father", "full name of the father"),
    "mother_full_name": ("mother", "mothers name", "mothers full name", "name of mother", "name of the mother",
                         "full name of mother", "full name of the mother"),
    "certificate_number": ("certificate no", "certificate number", "serial no", "serial number"),
    "registration_district": ("district", "registration district"),
    "date_of_registration": ("date of registration", "registration date", "date registered"),
}


LOOKUPS: dict[str, dict[str, str]] = {}
LABEL_PATTERNS: dict[str, list] = {}


# Models

class FieldSpec(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    name: str = Field(pattern=FIELD_NAME_PATTERN)
    kind: FieldKind
    required: bool


NIC_FIELDS = (
    FieldSpec(name="nic_number", kind="nic", required=True),
    FieldSpec(name="full_name", kind="name", required=True),
    FieldSpec(name="date_of_birth", kind="date", required=True),
    FieldSpec(name="gender", kind="gender", required=False),
    FieldSpec(name="place_of_birth", kind="place", required=False),
    FieldSpec(name="address", kind="address", required=False),
    FieldSpec(name="date_of_issue", kind="date", required=False),
)

BIRTH_CERTIFICATE_FIELDS = (
    FieldSpec(name="full_name", kind="name", required=True),
    FieldSpec(name="date_of_birth", kind="date", required=True),
    FieldSpec(name="gender", kind="gender", required=False),
    FieldSpec(name="place_of_birth", kind="place", required=False),
    FieldSpec(name="father_full_name", kind="name", required=False),
    FieldSpec(name="mother_full_name", kind="name", required=False),
    FieldSpec(name="certificate_number", kind="code", required=False),
    FieldSpec(name="registration_district", kind="place", required=False),
    FieldSpec(name="date_of_registration", kind="date", required=False),
)


# Public functions

def field_specs(document_type):
    """The FieldSpec tuple of a document type. Raises ValueError for an unknown type."""

    # Pick the field set of the document type
    if document_type == "nic":
        return NIC_FIELDS

    if document_type == "birth_certificate":
        return BIRTH_CERTIFICATE_FIELDS

    raise ValueError("Unknown document type")


def candidate_names(document_type):
    """Output field names in order; the address spec becomes ADDRESS_OUTPUTS."""

    # Walk the specs and expand the address into its two lines
    names = []
    for spec in field_specs(document_type):
        if spec.kind == "address":
            names.extend(ADDRESS_OUTPUTS)
        else:
            names.append(spec.name)

    return names


def label_key(text):
    """A printed label in comparable form: NFKC, lowercase, apostrophes removed, other non a-z0-9 runs as one space."""

    # Fold the characters and lower-case
    folded = unicodedata.normalize("NFKC", text).lower()

    # Drop apostrophes so "Father's" matches "fathers"
    for mark in APOSTROPHES:
        folded = folded.replace(mark, "")

    # Turn every other run of symbols into one space
    key = re.sub(r"[^a-z0-9]+", " ", folded).strip()

    return key


def field_for_label(document_type, text):
    """The field name a printed label means, or None."""

    # Look the label up in the table of the document type
    lookup = lookup_for(document_type)
    name = lookup.get(label_key(text))

    return name


def find_label(document_type, text):
    """(field name, text after the label) for the printed label a line holds, or None.

    The label may follow numbering or OCR noise, as in "3. Name" or "ae / Date of Birth", and its
    value may follow on the same line with or without a colon. The longest label wins, so
    "Name of Mother" is never read as "Name".
    """

    # Labels compare in folded form, like label_key
    folded = unicodedata.normalize("NFKC", text)

    for name, pattern in label_patterns(document_type):
        for found in pattern.finditer(folded):

            # An English word before the label makes the line a value, not a label
            if CONTENT_WORD.search(folded[:found.start()]):
                continue

            # "of" after the label means a longer label this table does not know
            rest = folded[found.end():].strip(LABEL_SEPARATORS)
            words = rest.split()
            if words and words[0].lower() in LABEL_CONTINUATIONS:
                continue

            return name, rest

    return None


def is_label_line(document_type, text):
    """True when the line holds a known label, alone or with its value."""

    found = find_label(document_type, text) is not None

    return found


def map_labels(document_type, ocr):
    """Find raw values by printed label in an OcrResult. Returns a LabelMatch; never raises for odd text."""

    values = {}
    used_lines = []

    # Pairs from the engine come first
    for pair in ocr.pairs:
        name = field_for_label(document_type, pair.label)
        if name is not None and name not in values:
            values[name] = RawValue(text=pair.value, side=pair.side, confidence=pair.confidence)

    # Walk the lines; a while loop lets consumed value lines be skipped
    lines = ocr.lines
    index = 0
    while index < len(lines):
        line = lines[index]

        # Lines without a known label are left for the other steps
        found = find_label(document_type, line.text)
        if found is None:
            index += 1
            continue

        # A label and its value on the same line
        name, rest = found
        if is_value_text(document_type, name, rest):
            if name not in values:
                values[name] = RawValue(text=cut_text(rest), side=line.side, confidence=line.confidence)
            used_lines.append(index)
            index += 1
            continue

        # The value lines under the label
        taken = take_value_lines(document_type, name, lines, index)
        if not taken:
            index += 1
            continue

        if name not in values:
            values[name] = join_lines(lines, index, taken)
        used_lines.append(index)
        used_lines.extend(taken)
        index = taken[-1] + 1

    match = LabelMatch(values=values, used_lines=used_lines)

    return match


# Helper functions

def labels_for(document_type):

    # Pick the label table of the document type
    if document_type == "nic":
        return NIC_LABELS

    if document_type == "birth_certificate":
        return BIRTH_CERTIFICATE_LABELS

    raise ValueError("Unknown document type")


def build_lookup(document_type):

    # Map every alias to its field name
    lookup = {}
    for name, aliases in labels_for(document_type).items():
        for alias in aliases:
            lookup[alias] = name

    return lookup


def lookup_for(document_type):

    # Build each lookup once, on first use; an unknown type raises
    if document_type not in LOOKUPS:
        LOOKUPS[document_type] = build_lookup(document_type)

    return LOOKUPS[document_type]


def alias_pattern(alias):

    # Words may be split by any symbols, and an apostrophe may sit inside a word, as in "Father's"
    apostrophe = "[" + re.escape(APOSTROPHES) + "]?"
    words = []
    for word in alias.split():
        letters = []
        for character in word:
            letters.append(re.escape(character))
        words.append(apostrophe.join(letters))

    # The label must be whole words, so "sex" never matches inside "Sussex"
    body = r"[^A-Za-z0-9]+".join(words)
    pattern = re.compile(r"(?<![A-Za-z0-9])" + body + r"(?![A-Za-z0-9])", re.IGNORECASE)

    return pattern


def label_patterns(document_type):

    # Build each table once, longest label first; an unknown type raises
    if document_type not in LABEL_PATTERNS:
        entries = []
        for name, aliases in labels_for(document_type).items():
            for alias in aliases:
                entries.append((len(alias), name, alias_pattern(alias)))
        entries.sort(key=lambda entry: entry[0], reverse=True)

        patterns = []
        for _, name, pattern in entries:
            patterns.append((name, pattern))
        LABEL_PATTERNS[document_type] = patterns

    return LABEL_PATTERNS[document_type]


def is_value_text(document_type, name, rest):

    # A gender may be one letter; any other value needs a real token, not OCR noise
    for spec in field_specs(document_type):
        if spec.name == name and spec.kind == "gender":
            return GENDER_VALUE.match(rest) is not None

    found = VALUE_TOKEN.search(rest) is not None

    return found


def cut_text(text):

    # An overlong value is cut, not rejected
    cut = text[:MAX_OCR_TEXT_LENGTH]

    return cut


def take_value_lines(document_type, name, lines, index):

    # An address may span three lines, any other value is one line
    limit = VALUE_MAX_LINES
    for spec in field_specs(document_type):
        if spec.name == name and spec.kind == "address":
            limit = ADDRESS_MAX_LINES

    # Take following lines of the same side that are not labels themselves
    taken = []
    position = index + 1
    while position < len(lines) and len(taken) < limit:
        candidate = lines[position]
        if candidate.side != lines[index].side or is_label_line(document_type, candidate.text):
            break
        taken.append(position)
        position += 1

    return taken


def join_lines(lines, index, taken):

    # Join the taken lines and keep the lowest known confidence
    texts = []
    lowest = None
    for position in taken:
        texts.append(lines[position].text)
        confidence = lines[position].confidence
        if confidence is not None and (lowest is None or confidence < lowest):
            lowest = confidence

    value = RawValue(text=cut_text(", ".join(texts)), side=lines[index].side, confidence=lowest)

    return value
