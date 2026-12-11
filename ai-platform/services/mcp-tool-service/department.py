"""Shared department contract and local synthetic fixtures; no citizen data."""
from pathlib import Path
from typing import Literal, Protocol
import hashlib

from pydantic import BaseModel, ConfigDict, Field, model_validator


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class FormField(StrictModel):
    name: str = Field(pattern=r"^[a-z][a-z0-9_]{0,63}$")
    type: Literal["string", "date"]
    required: bool
    expected_source: Literal["confirmed_profile", "citizen_if_missing"]


class RequiredDocument(StrictModel):
    document_type: Literal["NIC"]
    required: bool


DOCUMENT_URI = "govai-mock://forms/demo_tin_registration/1.0/document"
MAX_DOCUMENT_BYTES = 65536


class FormDocumentReference(StrictModel):
    filename: Literal["demo_tin_registration_v1.pdf"]
    media_type: Literal["application/pdf"]
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")


class FormDefinition(StrictModel):
    form_id: Literal["demo_tin_registration"]
    version: Literal["1.0"]
    title: str = Field(min_length=1, max_length=160)
    fields: list[FormField] = Field(min_length=1, max_length=32)
    required_documents: list[RequiredDocument] = Field(min_length=1, max_length=16)
    form_document: FormDocumentReference

    @model_validator(mode="after")
    def unique_fields(self) -> "FormDefinition":
        names = [item.name for item in self.fields]
        if len(names) != len(set(names)):
            raise ValueError("Duplicate field names in development fixture")
        return self


class MockResult(StrictModel):
    data_source: Literal["mock", "department_http"] = "mock"
    synthetic: Literal[True] = True
    official_submission_supported: Literal[False] = False


class ServiceSummary(StrictModel):
    service_id: str
    form_id: str
    form_version: str
    title: str


class ServiceCatalog(MockResult):
    services: list[ServiceSummary]


class ApplicationForm(MockResult):
    form_id: str
    version: str
    title: str
    fields: list[FormField]


class DocumentRequirements(MockResult):
    form_id: str
    version: str
    required_documents: list[RequiredDocument]


class FormDocument(MockResult):
    form_id: Literal["demo_tin_registration"]
    version: Literal["1.0"]
    filename: Literal["demo_tin_registration_v1.pdf"]
    media_type: Literal["application/pdf"]
    resource_uri: Literal["govai-mock://forms/demo_tin_registration/1.0/document"] = DOCUMENT_URI
    size_bytes: int = Field(gt=0, le=MAX_DOCUMENT_BYTES)
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")


class DepartmentError(Exception):
    """Only fixed, safe codes cross this boundary; never include request values."""
    def __init__(self, code: str):
        self.code = code
        super().__init__(code)


class DepartmentAdapter(Protocol):
    async def list_services(self) -> ServiceCatalog: ...
    async def get_form(self, form_id: str) -> ApplicationForm: ...
    async def get_requirements(self, form_id: str) -> DocumentRequirements: ...
    async def get_form_document(self, form_id: str) -> FormDocument: ...
    async def read_form_document(self, form_id: str) -> bytes: ...


class MockDepartmentAdapter:
    def __init__(self, fixture: Path | None = None, *, document: Path | None = None):
        path = fixture or Path(__file__).with_name("mock_department.json")
        raw = path.read_bytes()
        if len(raw) > 65536:
            raise ValueError("Development fixture exceeds size limit")
        self._form = FormDefinition.model_validate_json(raw)
        self._document_path = document or Path(__file__).parent / "fixtures" / self._form.form_document.filename

    def _owned_form(self, form_id: str) -> FormDefinition:
        if form_id != self._form.form_id:
            raise DepartmentError("form_not_found")
        return self._form.model_copy(deep=True)

    async def list_services(self) -> ServiceCatalog:
        form = self._owned_form(self._form.form_id)
        return ServiceCatalog(services=[ServiceSummary(
            service_id=form.form_id, form_id=form.form_id,
            form_version=form.version, title=form.title,
        )])

    async def get_form(self, form_id: str) -> ApplicationForm:
        form = self._owned_form(form_id)
        return ApplicationForm(form_id=form.form_id, version=form.version,
                               title=form.title, fields=form.fields)

    async def get_requirements(self, form_id: str) -> DocumentRequirements:
        form = self._owned_form(form_id)
        return DocumentRequirements(form_id=form.form_id, version=form.version,
                                    required_documents=form.required_documents)

    async def read_form_document(self, form_id: str) -> bytes:
        form = self._owned_form(form_id)
        try:
            with self._document_path.open("rb") as file:
                payload = file.read(MAX_DOCUMENT_BYTES + 1)
        except OSError:
            raise DepartmentError("form_document_unavailable") from None
        if len(payload) > MAX_DOCUMENT_BYTES:
            raise DepartmentError("form_document_too_large")
        if not payload.startswith(b"%PDF-") or b"%%EOF" not in payload[-1024:]:
            raise DepartmentError("invalid_form_document")
        if hashlib.sha256(payload).hexdigest() != form.form_document.sha256:
            raise DepartmentError("form_document_version_mismatch")
        return payload

    async def get_form_document(self, form_id: str) -> FormDocument:
        form = self._owned_form(form_id)
        payload = await self.read_form_document(form_id)
        return FormDocument(form_id=form.form_id, version=form.version,
                            filename=form.form_document.filename,
                            media_type=form.form_document.media_type,
                            size_bytes=len(payload), sha256=hashlib.sha256(payload).hexdigest())
