"""Wire schemas for the department catalogue, form and requirements responses."""

from pydantic import Field, model_validator

from govai_mcp.models.department import (
    DepartmentField,
    FormID,
    FormVersion,
    ServiceSummary,
    StrictModel,
)

# Models


class DepartmentCatalogResponse(StrictModel):
    """Validate the department catalogue before any form lookup."""

    services: list[ServiceSummary] = Field(max_length=50)


class DepartmentFormResponse(StrictModel):
    """Validate the wire schema without inventing profile-source policy."""

    form_id: FormID
    version: FormVersion
    title: str = Field(min_length=1, max_length=160)
    fields: list[DepartmentField] = Field(min_length=1, max_length=32)

    @model_validator(mode="after")
    def unique_fields(self) -> "DepartmentFormResponse":
        names = [item.name for item in self.fields]
        if len(set(names)) != len(names):
            raise ValueError("Duplicate form fields")
        return self


class DepartmentRequiredDocument(StrictModel):
    """Represent one item in the backend required-document list."""

    document_type: str = Field(pattern=r"^[a-z][a-z0-9_]{0,63}$")
    title: str = Field(min_length=1, max_length=160)


class DepartmentRequirementsResponse(StrictModel):
    """Preserve typed rules for comparison with the matching form schema."""

    form_id: FormID
    version: FormVersion
    required_documents: list[DepartmentRequiredDocument] = Field(max_length=16)
    validation_rules: list[DepartmentField] = Field(min_length=1, max_length=32)
