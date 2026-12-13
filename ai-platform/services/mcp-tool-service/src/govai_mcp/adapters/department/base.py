"""Department adapter interface and safe error boundary."""

from typing import Protocol

from govai_mcp.models.department import (
    ApplicationForm,
    DocumentRequirements,
    FormDocument,
    ServiceCatalog,
)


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
    async def read_form_document(
        self, form_id: str, *, version: str | None = None
    ) -> bytes: ...
