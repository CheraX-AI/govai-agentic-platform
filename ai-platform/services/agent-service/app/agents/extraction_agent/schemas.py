"""Data models of the Data Extraction Agent: images, OCR output and candidate fields."""

import re
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

DOCUMENT_TYPES = ("nic", "birth_certificate")
FIELD_NAME_PATTERN = r"^[a-z][a-z0-9_]{0,63}$"
CODE_PATTERN = r"^[a-z][a-z0-9_]{0,63}$"
ENGINE_PATTERN = r"^[a-z][a-z0-9_.-]{0,39}$"
# Matches core-service's largest stored image (CORE_EXTRACTION_MAX_IMAGE_BYTES upper bound)
MAX_IMAGE_BYTES = 6 * 1024 * 1024
MAX_OCR_LINES = 200
MAX_OCR_PAIRS = 100
MAX_OCR_TEXT_LENGTH = 500
MAX_LABEL_LENGTH = 80
MAX_VALUE_LENGTH = 300
MAX_ISSUES = 30
JPEG_MAGIC = b"\xff\xd8\xff"
PNG_MAGIC = b"\x89PNG\r\n\x1a\n"

DocumentType = Literal["nic", "birth_certificate"]
Side = Literal["front", "back"]
MediaType = Literal["image/jpeg", "image/png"]
Confidence = Literal["high", "medium", "low"]
Origin = Literal["ocr_label", "model"]
NicFormat = Literal["old", "new"]
FieldName = Annotated[str, Field(pattern=FIELD_NAME_PATTERN)]
IssueCode = Annotated[str, Field(pattern=CODE_PATTERN)]


# Helper functions

def collapse_whitespace(value):

    # Collapse whitespace in text; other types pass through for validation to reject
    if isinstance(value, str):
        cleaned = " ".join(value.split())
        return cleaned

    return value


# Models

class DocumentImage(BaseModel):
    model_config = ConfigDict(extra="forbid")
    side: Side
    media_type: MediaType
    data: bytes = Field(min_length=1, max_length=MAX_IMAGE_BYTES, repr=False)

    @model_validator(mode="after")
    def check_magic(self):

        # The bytes must start like the declared image type
        magic = JPEG_MAGIC if self.media_type == "image/jpeg" else PNG_MAGIC
        if not self.data.startswith(magic):
            raise ValueError("Image bytes do not match the media type")

        return self


class OcrLine(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: str = Field(min_length=1, max_length=MAX_OCR_TEXT_LENGTH, repr=False)
    side: Side
    confidence: float | None = Field(default=None, ge=0, le=1, allow_inf_nan=False)

    @field_validator("text", mode="before")
    @classmethod
    def clean_line_text(cls, value):

        cleaned = collapse_whitespace(value)

        return cleaned


class OcrPair(BaseModel):
    model_config = ConfigDict(extra="forbid")
    label: str = Field(min_length=1, max_length=MAX_LABEL_LENGTH)
    value: str = Field(min_length=1, max_length=MAX_OCR_TEXT_LENGTH, repr=False)
    side: Side
    confidence: float | None = Field(default=None, ge=0, le=1, allow_inf_nan=False)

    @field_validator("label", "value", mode="before")
    @classmethod
    def clean_pair_text(cls, value):

        cleaned = collapse_whitespace(value)

        return cleaned


class OcrResult(BaseModel):
    model_config = ConfigDict(extra="forbid")
    engine: str = Field(pattern=ENGINE_PATTERN)
    lines: list[OcrLine] = Field(default_factory=list, max_length=MAX_OCR_LINES)
    pairs: list[OcrPair] = Field(default_factory=list, max_length=MAX_OCR_PAIRS)


class RawValue(BaseModel):
    """Text found under a printed label, before normalization."""

    model_config = ConfigDict(extra="forbid")
    text: str = Field(min_length=1, max_length=MAX_OCR_TEXT_LENGTH, repr=False)
    side: Side
    confidence: float | None = Field(default=None, ge=0, le=1, allow_inf_nan=False)


class LabelMatch(BaseModel):
    """Raw values found by label, and the OCR line indexes they used."""

    model_config = ConfigDict(extra="forbid")
    values: dict[str, RawValue] = Field(default_factory=dict)
    used_lines: list[int] = Field(default_factory=list)


class AddressLines(BaseModel):
    model_config = ConfigDict(extra="forbid")
    line_1: str = Field(min_length=1, max_length=150, repr=False)
    line_2: str | None = Field(default=None, min_length=1, max_length=150, repr=False)


class CandidateField(BaseModel):
    model_config = ConfigDict(extra="forbid")
    value: str | None = Field(default=None, min_length=1, max_length=MAX_VALUE_LENGTH, repr=False)
    confidence: Confidence = "low"
    origin: Origin | None = None
    side: Side | None = None

    @model_validator(mode="after")
    def check_empty(self):

        # An empty field carries no confidence, origin or side
        if self.value is None:
            self.confidence = "low"
            self.origin = None
            self.side = None

        # A value must say where it came from
        elif self.origin is None:
            raise ValueError("A value needs an origin")

        return self


class ExtractionResult(BaseModel):
    """Contract C1 v1: candidate fields of one document; a missing value is null, never guessed."""

    model_config = ConfigDict(extra="forbid")
    version: Literal[1] = 1
    document_type: DocumentType
    nic_format: NicFormat | None = None
    fields: dict[str, CandidateField] = Field(default_factory=dict)
    issues: list[IssueCode] = Field(default_factory=list, max_length=MAX_ISSUES)

    @model_validator(mode="after")
    def check_result(self):

        # Every field name must be a valid profile field name
        for name in self.fields:
            if not re.fullmatch(FIELD_NAME_PATTERN, name):
                raise ValueError("Invalid field name")

        # Only a NIC has a NIC format
        if self.nic_format is not None and self.document_type != "nic":
            raise ValueError("Only a NIC has a NIC format")

        # Issue codes must not repeat
        if len(set(self.issues)) != len(self.issues):
            raise ValueError("Issues must be unique")

        return self
