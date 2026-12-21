"""Data models used by the Application Agent; tool data, flow state and turn results."""

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

ID_PATTERN = r"^[A-Za-z0-9][A-Za-z0-9_.:-]{0,99}$"
FIELD_NAME_PATTERN = r"^[a-z][a-z0-9_]{0,63}$"
CODE_PATTERN = r"^[a-z][a-z0-9_]{0,63}$"
VERSION_PATTERN = r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,39}$"
MAX_TITLE_LENGTH = 200
MAX_LABEL_LENGTH = 80
MAX_VALUE_LENGTH = 1000
MAX_PENDING_FIELDS = 20
# Matches the chat contract's item limits
MAX_CARD_FIELDS = 20
MAX_OPTIONS = 6
MAX_OPTION_LENGTH = 80

FieldType = Literal["string", "date", "email", "phone"]
FieldSource = Literal["profile", "account", "citizen_input"]
# Where a value came from; "document" is a value the citizen confirmed from an uploaded document
ValueSource = Literal["document", "profile", "account", "citizen_input"]
# "review" waits for the citizen to confirm the filled draft, change a detail, or cancel
FlowStage = Literal["consent", "choice", "upload", "fields", "review"]
DraftStatus = Literal["incomplete", "ready_for_review", "reviewed"]
Outcome = Literal[
    "no_service",
    "which_service",
    "consent",
    "choice",
    "upload_wait",
    "upload_saved",
    "cancelled",
    "profile_review",
    "asked",
    "retry",
    "draft_ready",
    "draft_saved",
    "review",
    "which_detail",
    "edit_value",
    "locked_detail",
    "confirmed",
]
FieldName = Annotated[str, Field(pattern=FIELD_NAME_PATTERN)]


# Models

# TODO: tool models mirror the proposed contracts C3 and C4; update them when the contracts are frozen
class DepartmentService(BaseModel):
    model_config = ConfigDict(extra="forbid")
    service_id: str = Field(pattern=ID_PATTERN)
    title: str = Field(min_length=1, max_length=MAX_TITLE_LENGTH)
    form_id: str = Field(pattern=ID_PATTERN)

    @field_validator("title", mode="before")
    @classmethod
    def clean_title(cls, value):

        cleaned = clean_text(value)

        return cleaned


class FormField(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: FieldName
    label: str = Field(min_length=1, max_length=MAX_LABEL_LENGTH)
    type: FieldType
    required: bool
    source: FieldSource

    @field_validator("label", mode="before")
    @classmethod
    def clean_label(cls, value):

        cleaned = clean_text(value)

        return cleaned


class ApplicationForm(BaseModel):
    model_config = ConfigDict(extra="forbid")
    form_id: str = Field(pattern=ID_PATTERN)
    version: str = Field(pattern=VERSION_PATTERN)
    title: str = Field(min_length=1, max_length=MAX_TITLE_LENGTH)
    fields: list[FormField] = Field(min_length=1)

    @field_validator("title", mode="before")
    @classmethod
    def clean_title(cls, value):

        cleaned = clean_text(value)

        return cleaned

    @model_validator(mode="after")
    def check_names(self):

        names = set()
        for field in self.fields:
            if field.name in names:
                raise ValueError("Field names must be unique")
            names.add(field.name)

        return self


class RequiredDocument(BaseModel):
    model_config = ConfigDict(extra="forbid")
    document_type: str = Field(pattern=CODE_PATTERN)
    required: bool
    title: str | None = Field(default=None, min_length=1, max_length=MAX_TITLE_LENGTH)

    @field_validator("title", mode="before")
    @classmethod
    def clean_title(cls, value):

        cleaned = clean_text(value)

        return cleaned


class FieldValue(BaseModel):
    """One personal value and where it came from; the value is hidden from repr and logs."""

    model_config = ConfigDict(extra="forbid")
    value: str = Field(min_length=1, max_length=MAX_VALUE_LENGTH, repr=False)
    source: ValueSource


class CitizenProfile(BaseModel):
    model_config = ConfigDict(extra="forbid")
    fields: dict[str, FieldValue] = Field(default_factory=dict)


class DocumentStatus(BaseModel):
    model_config = ConfigDict(extra="forbid")
    document_id: str = Field(pattern=ID_PATTERN)
    document_type: str = Field(pattern=CODE_PATTERN)
    review_status: str = Field(pattern=CODE_PATTERN)


class FieldError(BaseModel):
    model_config = ConfigDict(extra="forbid")
    field: FieldName
    code: str = Field(pattern=CODE_PATTERN)


class DraftInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    form_id: str = Field(pattern=ID_PATTERN)
    form_version: str = Field(pattern=VERSION_PATTERN)
    draft_id: str | None = Field(default=None, pattern=ID_PATTERN)
    field_values: dict[str, FieldValue] = Field(default_factory=dict)
    missing_fields: list[FieldName] = Field(default_factory=list)


class DraftResult(BaseModel):
    model_config = ConfigDict(extra="forbid")
    draft_id: str = Field(pattern=ID_PATTERN)
    status: DraftStatus
    validation_errors: list[FieldError] = Field(default_factory=list)


class ApplicationDraft(BaseModel):
    model_config = ConfigDict(extra="forbid")
    draft_id: str = Field(pattern=ID_PATTERN)
    form_id: str = Field(pattern=ID_PATTERN)
    form_version: str = Field(pattern=VERSION_PATTERN)
    status: DraftStatus
    field_values: dict[str, FieldValue] = Field(default_factory=dict)


class ApplicationFlow(BaseModel):
    """The application in progress kept in graph state: IDs, the stage, the citizen's choices and pending field names, never values."""

    model_config = ConfigDict(extra="forbid")
    form_id: str = Field(pattern=ID_PATTERN)
    form_version: str = Field(pattern=VERSION_PATTERN)
    draft_id: str | None = Field(default=None, pattern=ID_PATTERN)
    # A flow saved before stages existed waits for field answers
    stage: FlowStage = "fields"
    # None until asked; True lets the agent read the saved profile and documents
    consent: bool | None = None
    # The citizen chose to type the details, so no upload is offered again
    manual: bool = False
    pending_fields: list[FieldName] = Field(default_factory=list, max_length=MAX_PENDING_FIELDS)

    @model_validator(mode="after")
    def check_stage(self):

        # Only the fields stage waits for field answers, and it always waits for at least one
        if self.stage == "fields" and not self.pending_fields:
            raise ValueError("The fields stage needs pending fields")
        if self.stage != "fields" and self.pending_fields:
            raise ValueError("Only the fields stage has pending fields")

        # The review stage is about one saved draft
        if self.stage == "review" and not self.draft_id:
            raise ValueError("The review stage needs a draft")

        return self


class ServiceChoice(BaseModel):
    model_config = ConfigDict(extra="forbid")
    decision: Literal["match", "ambiguous", "none"]
    service_id: str | None = None

    @model_validator(mode="after")
    def check_service(self):

        if self.decision == "match" and not self.service_id:
            raise ValueError("A match needs a service_id")
        if self.decision != "match":
            self.service_id = None

        return self


class FieldMapping(BaseModel):
    model_config = ConfigDict(extra="forbid")
    filled: dict[str, FieldValue] = Field(default_factory=dict)
    missing_profile: list[str] = Field(default_factory=list)
    missing_input: list[FormField] = Field(default_factory=list)


class CardField(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: FieldName
    label: str = Field(min_length=1, max_length=MAX_LABEL_LENGTH)


class DraftCard(BaseModel):
    """What the chat needs to show a draft: its ID, the form title and the field labels; the values are loaded by the web app."""

    model_config = ConfigDict(extra="forbid")
    draft_id: str = Field(pattern=ID_PATTERN)
    title: str = Field(min_length=1, max_length=MAX_TITLE_LENGTH)
    fields: list[CardField] = Field(min_length=1, max_length=MAX_CARD_FIELDS)


class ApplicationTurn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reply: str = Field(min_length=1)
    outcome: Outcome
    flow: ApplicationFlow | None = None
    draft_id: str | None = None
    # Choices the citizen can pick above the message box; each is sent back as the citizen's reply
    options: list[Annotated[str, Field(min_length=1, max_length=MAX_OPTION_LENGTH)]] = Field(default_factory=list, max_length=MAX_OPTIONS)
    card: DraftCard | None = None


# Helper functions

def clean_text(value):

    # A non-text value is returned as it is, so Pydantic reports the type error
    if isinstance(value, str):
        cleaned = " ".join(value.split())
        return cleaned

    return value
