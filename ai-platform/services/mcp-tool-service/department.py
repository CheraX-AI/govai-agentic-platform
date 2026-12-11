"""Department boundary and synthetic fixtures; no citizen data or network calls."""
from pathlib import Path
from typing import Literal, Protocol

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


class FormDefinition(StrictModel):
    form_id: Literal["demo_tin_registration"]
    version: Literal["1.0"]
    title: str = Field(min_length=1, max_length=160)
    fields: list[FormField] = Field(min_length=1, max_length=32)
    required_documents: list[RequiredDocument] = Field(min_length=1, max_length=16)

    @model_validator(mode="after")
    def unique_fields(self) -> "FormDefinition":
        names = [item.name for item in self.fields]
        if len(names) != len(set(names)):
            raise ValueError("Duplicate field names in development fixture")
        return self


class MockResult(StrictModel):
    data_source: Literal["mock"] = "mock"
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


class DepartmentError(Exception):
    """Only fixed, safe codes cross this boundary; never include request values."""
    def __init__(self, code: str):
        self.code = code
        super().__init__(code)


class DepartmentAdapter(Protocol):
    async def list_services(self) -> ServiceCatalog: ...
    async def get_form(self, form_id: str) -> ApplicationForm: ...
    async def get_requirements(self, form_id: str) -> DocumentRequirements: ...


class MockDepartmentAdapter:
    def __init__(self, fixture: Path | None = None):
        path = fixture or Path(__file__).with_name("mock_department.json")
        raw = path.read_bytes()
        if len(raw) > 65536:
            raise ValueError("Development fixture exceeds size limit")
        self._form = FormDefinition.model_validate_json(raw)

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
