"""Strict schemas for the HTTP-backed department tools; no citizen records."""

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


class StrictModel(BaseModel):
    """Reject unknown properties and implicit coercion at contract boundaries."""

    model_config = ConfigDict(extra="forbid", strict=True)


ID_PATTERN = r"^[A-Za-z0-9][A-Za-z0-9_-]{0,99}$"
VERSION_PATTERN = r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,39}$"
FormID = Annotated[str, Field(pattern=ID_PATTERN, max_length=100)]
FormVersion = Annotated[str, Field(pattern=VERSION_PATTERN, max_length=40)]


class DepartmentField(StrictModel):
    """Actual department wire field; source/consent policy is not backend metadata."""

    name: str = Field(pattern=r"^[a-z][a-z0-9_]{0,63}$")
    type: Literal["string", "date"]
    required: bool
    format: Literal["date", "email"] | None = None
    label: str | None = Field(default=None, min_length=1, max_length=160)
    source: Literal["profile", "account", "citizen_input"] | None = None

    @model_validator(mode="after")
    def compatible_format(self) -> "DepartmentField":
        """Reject format/type combinations the current contract does not support."""
        if self.format == "email" and self.type != "string":
            raise ValueError("Unsupported field type/format combination")
        if self.format == "date" and self.type != "date":
            raise ValueError("Unsupported field type/format combination")
        return self


class FormField(DepartmentField):
    """Expose department field metadata without inventing citizen-source policy."""


class RequiredDocument(StrictModel):
    """Keep the canonical document type and its required-list interpretation."""

    document_type: str = Field(pattern=r"^[A-Za-z][A-Za-z0-9_]{0,63}$")
    required: bool
    title: str | None = Field(default=None, min_length=1, max_length=160)


MAX_DOCUMENT_BYTES = 65536
MAX_DOCUMENT_BYTES_LIMIT = 5242880


class DepartmentResult(StrictModel):
    """Labels how the result was obtained and whether the department data is synthetic."""

    data_source: Literal["department_http"] = "department_http"
    synthetic: bool
    official_submission_supported: Literal[False] = False


class ServiceSummary(StrictModel):
    """Identify a catalogue entry and its currently advertised form version."""

    service_id: FormID
    form_id: FormID
    form_version: FormVersion
    title: str = Field(min_length=1, max_length=160)


class ServiceCatalog(DepartmentResult):
    services: list[ServiceSummary]


class ApplicationForm(DepartmentResult):
    """Expose bounded form metadata rather than filled citizen application data."""

    form_id: FormID
    version: FormVersion
    title: str
    fields: list[FormField]


class DocumentRequirements(DepartmentResult):
    """Expose required documents and matching rules without validating draft values."""

    form_id: FormID
    version: FormVersion
    required_documents: list[RequiredDocument]
    validation_rules: list[DepartmentField] | None = None


class FormDocument(DepartmentResult):
    """Expose a PDF resource reference and explicit hash-verification provenance."""

    form_id: FormID
    version: FormVersion
    filename: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,119}\.pdf$")
    media_type: Literal["application/pdf"]
    resource_uri: str = Field(max_length=300)
    size_bytes: int = Field(gt=0, le=MAX_DOCUMENT_BYTES_LIMIT)
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    hash_verification: Literal["reviewed_pin", "calculated_only"]

    @model_validator(mode="after")
    def safe_filename(self) -> "FormDocument":
        """Reject traversal-like names even though no file is written from this value."""
        if ".." in self.filename:
            raise ValueError("Unsafe document filename")
        return self
