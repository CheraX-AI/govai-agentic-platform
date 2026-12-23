"""Data Extraction Agent: OCR, label mapping, shape matching, a second reading, model alignment and cross-checks."""

import datetime
import logging

from app.agents.extraction_agent.align import align_fields
from app.agents.extraction_agent.fields import candidate_names, field_specs, map_labels
from app.agents.extraction_agent.nic import (
    nic_matches_birth_date,
    nic_matches_gender,
    normalize_nic,
)
from app.agents.extraction_agent.normalize import (
    normalize_value,
    split_address,
    to_confidence,
)
from app.agents.extraction_agent.patterns import find_nic_number, nic_birth_values
from app.agents.extraction_agent.ports import OcrRejectedError, OcrUnavailableError
from app.agents.extraction_agent.schemas import (
    DOCUMENT_TYPES,
    CandidateField,
    ExtractionResult,
)
from app.agents.json_reply import ModelReplyError
from app.llm.exceptions import LLMError

logger = logging.getLogger(__name__)

MIN_ALIGN_SECONDS = 5
MIN_SECOND_READING_SECONDS = 8
# A model-aligned value is never "high"
MODEL_CONFIDENCE = "medium"
CROSS_CHECK_CONFIDENCE = "low"
# A NIC number found by its shape is never "high"; a value worked out from it is "low", so the citizen checks it
SHAPE_CONFIDENCE = "medium"
DERIVED_CONFIDENCE = "low"
# Contract C1 has only "ocr_label" and "model"; a value a vision model read, or worked out from it, is "model"
MODEL_ENGINES = ("azure_openai_vision",)
NIC_DERIVED_FIELDS = ("date_of_birth", "gender")


# Errors

class ExtractionInputError(ValueError):
    """The images do not fit the document type; the message is fixed and safe to return."""


# Public classes

class ExtractionAgent:
    """Turns the OCR text of a NIC or birth certificate into checked candidate fields."""

    def __init__(self, ocr_engine, provider=None, today=None, second_engine=None):

        # provider None turns alignment off; second_engine None turns the second reading off;
        # today returns a datetime.date
        self.ocr_engine = ocr_engine
        self.provider = provider
        self.today = today if today is not None else datetime.date.today
        self.second_engine = second_engine

    def extract(self, document_type, images, seconds_left, request_id=None):
        """Return an ExtractionResult. Raises ExtractionInputError, OcrUnavailableError or OcrRejectedError."""

        # Check the images fit the document type
        check_images(document_type, images)

        # Read the text; OCR errors propagate unchanged
        ocr = self.ocr_engine.read(images, seconds_left)

        # Map the printed labels to raw values
        today = self.today()
        specs = field_specs(document_type)
        match = map_labels(document_type, ocr)
        had_text = set()
        issues = []

        # Normalize the label values, then find the NIC number by its shape
        values = label_values(specs, match, had_text, today, origin_of(ocr))
        shape_values(document_type, ocr, values, issues, today)

        # Read the images again with another layout for the fields still empty
        self.read_again(document_type, specs, images, values, had_text, issues, seconds_left, today)

        # Ask the model about the fields the text did not give
        if not ocr.lines and not ocr.pairs:
            if not values:
                issues.append("unreadable_image")
        else:
            self.align_leftovers(document_type, specs, ocr, match, values, had_text, issues, seconds_left, today)

        # Fill the birth date and gender the NIC number encodes, when the card text did not give them
        if document_type == "nic":
            nic_values(values, had_text, issues, today)

        # Build the candidate fields and cross-check the NIC
        fields = build_fields(document_type, specs, values)
        nic_format = None
        if document_type == "nic":
            nic_format = nic_format_of(fields)
            cross_check(fields, issues)

        # Report fields with no value
        field_issues(specs, values, had_text, issues)

        # Build the result with unique issues in order
        unique = []
        for issue in issues:
            if issue not in unique:
                unique.append(issue)
        result = ExtractionResult(document_type=document_type, nic_format=nic_format, fields=fields, issues=unique)

        # Log counts and labels only, never values
        filled = 0
        for field in fields.values():
            if field.value is not None:
                filled += 1
        logger.info(
            "document extracted",
            extra={
                "request_id": request_id,
                "document_type": document_type,
                "engine": ocr.engine,
                "filled_count": filled,
                "issue_count": len(unique),
            },
        )

        return result

    def read_again(self, document_type, specs, images, values, had_text, issues, seconds_left, today):
        """Fill empty fields from a second OCR reading; values already found are never replaced."""

        # Only with a second engine and while a field is still empty
        if self.second_engine is None:
            return

        missing = []
        for spec in specs:
            if spec.name not in values:
                missing.append(spec)
        if not missing:
            return

        # Not enough time for another reading
        if seconds_left() < MIN_SECOND_READING_SECONDS:
            issues.append("second_reading_skipped")
            return

        try:
            # Read the same images with the second layout
            ocr = self.second_engine.read(images, seconds_left)

        except (OcrUnavailableError, OcrRejectedError):
            # The first reading stands; a failed second one only loses the extra fields
            issues.append("second_reading_unavailable")
            return

        # Take label values for the missing fields only, then the NIC number by its shape
        match = map_labels(document_type, ocr)
        values.update(label_values(missing, match, had_text, today, origin_of(ocr)))
        shape_values(document_type, ocr, values, issues, today)

    def align_leftovers(self, document_type, specs, ocr, match, values, had_text, issues, seconds_left, today):

        # Fields the labels did not give
        leftover = []
        for spec in specs:
            if spec.name not in values:
                leftover.append(spec)
        if not leftover or self.provider is None:
            return

        # Not enough time for a model call
        if seconds_left() < MIN_ALIGN_SECONDS:
            issues.append("alignment_skipped")
            return

        # Send only lines no label used
        lines = []
        for index, line in enumerate(ocr.lines):
            if index not in match.used_lines:
                lines.append(line.text)
        if not lines:
            return

        try:
            # Ask the model to place the leftover lines
            found = align_fields(self.provider, document_type, leftover, lines, seconds_left)

        except LLMError:
            issues.append("alignment_unavailable")
            return

        except ModelReplyError:
            issues.append("alignment_invalid")
            return

        # Normalize what the model found
        for spec in leftover:
            if spec.name not in found:
                continue
            had_text.add(spec.name)
            normalized = normalize_spec(spec, found[spec.name], today)
            if normalized is not None:
                values[spec.name] = (normalized, MODEL_CONFIDENCE, "model", None)


# Public functions

def check_images(document_type, images):
    """Raise ExtractionInputError unless the sides fit the document type."""

    # The type must be known
    if document_type not in DOCUMENT_TYPES:
        raise ExtractionInputError("Unknown document type")

    # One or two images
    if len(images) < 1 or len(images) > 2:
        raise ExtractionInputError("Send one or two images")

    # Each side once
    sides = []
    for image in images:
        sides.append(image.side)
    if len(set(sides)) != len(sides):
        raise ExtractionInputError("Each side may be sent once")

    # The front is required
    if "front" not in sides:
        raise ExtractionInputError("The front image is required")

    # A birth certificate has one image
    if document_type == "birth_certificate" and "back" in sides:
        raise ExtractionInputError("A birth certificate has one image")


def create_extraction_agent(ocr_engine, provider, second_engine=None):
    """Build the agent with today's date from the system clock."""

    agent = ExtractionAgent(ocr_engine, provider, today=datetime.date.today, second_engine=second_engine)

    return agent


# Helper functions

def normalize_spec(spec, text, today):

    # Addresses split into two lines; other kinds have their own normalizer
    if spec.kind == "address":
        address = split_address(text)
        return address

    normalized = normalize_value(spec.kind, text, today)

    return normalized


def origin_of(ocr):

    origin = "model" if ocr.engine in MODEL_ENGINES else "ocr_label"

    return origin


def label_values(specs, match, had_text, today, origin="ocr_label"):

    # Normalize each value found by label
    values = {}
    for spec in specs:
        raw = match.values.get(spec.name)
        if raw is None:
            continue

        had_text.add(spec.name)
        normalized = normalize_spec(spec, raw.text, today)
        if normalized is not None:
            values[spec.name] = (normalized, to_confidence(raw.confidence), origin, raw.side)

    return values


def shape_values(document_type, ocr, values, issues, today):

    # Only a NIC has a number with a fixed shape; a number found by its label wins
    if document_type != "nic" or "nic_number" in values:
        return

    found = find_nic_number(ocr.lines)
    if found is None:
        return

    # Store it like a label value, but never above "medium"
    number, line = found
    confidence = to_confidence(line.confidence)
    if confidence == "high":
        confidence = SHAPE_CONFIDENCE
    values["nic_number"] = (normalize_value("nic", number, today), confidence, origin_of(ocr), line.side)
    issues.append("nic_number_found_by_shape")


def nic_values(values, had_text, issues, today):

    # Without a NIC number there is nothing to work out
    entry = values.get("nic_number")
    if entry is None:
        return

    number, _, origin, side = entry
    encoded = nic_birth_values(number, today)

    # Fill only fields the card text did not give; the citizen checks each one
    for name in NIC_DERIVED_FIELDS:
        if name in values or name not in encoded:
            continue

        # Printed text that could not be read is still reported, so the review says why
        if name in had_text:
            issues.append(f"{name}_invalid")

        values[name] = (encoded[name], DERIVED_CONFIDENCE, origin, side)
        issues.append(f"{name}_from_nic")


def build_fields(document_type, specs, values):

    # Fill every candidate name in order; a missing value stays empty
    fields = {}
    for spec in specs:
        entry = values.get(spec.name)

        if spec.kind == "address":
            fields["address_line_1"] = CandidateField()
            fields["address_line_2"] = CandidateField()
            if entry is not None:
                address, confidence, origin, side = entry
                fields["address_line_1"] = CandidateField(value=address.line_1, confidence=confidence, origin=origin, side=side)
                if address.line_2 is not None:
                    fields["address_line_2"] = CandidateField(value=address.line_2, confidence=confidence, origin=origin, side=side)
        elif entry is not None:
            value, confidence, origin, side = entry
            fields[spec.name] = CandidateField(value=value, confidence=confidence, origin=origin, side=side)
        else:
            fields[spec.name] = CandidateField()

    # Keep the order of candidate_names
    ordered = {}
    for name in candidate_names(document_type):
        ordered[name] = fields[name]

    return ordered


def nic_format_of(fields):

    # The format follows the NIC number, when there is one
    number = fields["nic_number"].value
    if number is None:
        return None

    nic = normalize_nic(number)
    nic_format = nic.format if nic is not None else None

    return nic_format


def cross_check(fields, issues):

    # Without a NIC there is nothing to check against
    number = fields["nic_number"].value
    if number is None:
        return

    # The birth date, when read, must agree with the NIC
    birth_date = fields["date_of_birth"].value
    if birth_date is not None and not nic_matches_birth_date(number, birth_date):
        issues.append("nic_birth_date_mismatch")
        for name in ("nic_number", "date_of_birth"):
            fields[name] = fields[name].model_copy(update={"confidence": CROSS_CHECK_CONFIDENCE})

    # The gender, when read, must agree with the NIC
    gender = fields["gender"].value
    if gender is not None and not nic_matches_gender(number, gender):
        issues.append("nic_gender_mismatch")
        fields["gender"] = fields["gender"].model_copy(update={"confidence": CROSS_CHECK_CONFIDENCE})


def field_issues(specs, values, had_text, issues):

    # A field with text but no usable value is invalid; a required field with no text is missing
    for spec in specs:
        if spec.name in values:
            continue

        if spec.name in had_text:
            issues.append(f"{spec.name}_invalid")
        elif spec.required:
            issues.append(f"{spec.name}_missing")
