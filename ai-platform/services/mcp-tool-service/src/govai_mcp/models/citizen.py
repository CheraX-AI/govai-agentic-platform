"""Strict models for the citizen profile, document status and draft tools; values are never logged."""

from typing import Annotated, Literal

from pydantic import Field

from govai_mcp.models.department import FormID, FormVersion, StrictModel

FIELD_NAME_PATTERN = r"^[a-z][a-z0-9_]{0,63}$"
RECORD_ID_PATTERN = r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$"
CODE_PATTERN = r"^[a-z][a-z0-9_]{0,63}$"
MAX_FIELDS = 60

FieldName = Annotated[str, Field(pattern=FIELD_NAME_PATTERN)]
RecordID = Annotated[str, Field(pattern=RECORD_ID_PATTERN)]
ValueSource = Literal["document", "profile", "account", "citizen_input"]
DraftStatus = Literal["incomplete", "ready_for_review", "reviewed"]


# Models

class FieldValue(StrictModel):
    """One value and where it came from."""

    value: str = Field(min_length=1, max_length=1000, repr=False)
    source: ValueSource


class CitizenProfile(StrictModel):
    """The citizen's confirmed values by field name."""

    fields: dict[FieldName, FieldValue] = Field(max_length=MAX_FIELDS)


class DocumentStatus(StrictModel):
    """A document's type and review status, never its values."""

    document_id: RecordID
    document_type: str = Field(pattern=CODE_PATTERN)
    review_status: Literal["pending", "processing", "completed", "failed", "confirmed", "discarded"]


class CitizenDocuments(StrictModel):
    """The citizen's documents with their review status."""

    documents: list[DocumentStatus] = Field(max_length=50)


class FieldError(StrictModel):
    """A field core refused to keep, with a fixed code."""

    field: FieldName
    code: str = Field(pattern=CODE_PATTERN)


class DraftResult(StrictModel):
    """The outcome of saving a draft."""

    draft_id: RecordID
    status: DraftStatus
    validation_errors: list[FieldError] = Field(max_length=MAX_FIELDS)


class DraftReview(StrictModel):
    """The citizen's confirmation of a ready draft; nothing is submitted."""

    draft_id: RecordID
    status: Literal["reviewed"]


class ApplicationDraft(StrictModel):
    """A saved review-only draft."""

    draft_id: RecordID
    form_id: FormID
    form_version: FormVersion
    status: DraftStatus
    field_values: dict[FieldName, FieldValue] = Field(max_length=MAX_FIELDS)
    missing_fields: list[FieldName] = Field(max_length=MAX_FIELDS)
