"""Converts MCP tool results into the Application Agent's own models, and drafts into tool arguments."""

from pydantic import ValidationError

from app.agents.application_agent.ports import ToolRejectedError
from app.agents.application_agent.schemas import (
    ApplicationDraft,
    ApplicationForm,
    CitizenProfile,
    DepartmentService,
    DocumentStatus,
    DraftResult,
    FieldError,
    FieldValue,
    FormField,
    RequiredDocument,
)

SHAPE_MESSAGE = "MCP tool result has an unexpected shape"
FIELD_MESSAGE = "MCP form field has no label or source"


# Public functions

def to_services(data):

    # Keep the three keys the agent uses; the form version and envelope are dropped
    try:
        services = []
        for item in data["services"]:
            services.append(DepartmentService(service_id=item["service_id"], title=item["title"], form_id=item["form_id"]))

    except (KeyError, AttributeError, TypeError, ValidationError):
        raise ToolRejectedError(SHAPE_MESSAGE) from None

    return services


def to_form(data):

    try:
        fields = []
        for item in data["fields"]:
            fields.append(to_field(item))

        form = ApplicationForm(form_id=data["form_id"], version=data["version"], title=data["title"], fields=fields)

    except (KeyError, TypeError, ValidationError):
        raise ToolRejectedError(SHAPE_MESSAGE) from None

    return form


def to_field(item):

    try:
        # TODO: department sends label and source once contract C3 is frozen (plan C5)
        label = item.get("label")
        source = item.get("source")
        if not label or not source:
            raise ToolRejectedError(FIELD_MESSAGE)

        field = FormField(name=item["name"], label=label, type=field_type(item), required=item["required"], source=source)

    except (KeyError, AttributeError, TypeError, ValidationError):
        raise ToolRejectedError(SHAPE_MESSAGE) from None

    return field


def to_required(data):

    try:
        required = []
        for item in data["required_documents"]:
            required.append(RequiredDocument(document_type=item["document_type"], required=item["required"], title=item.get("title")))

    except (KeyError, AttributeError, TypeError, ValidationError):
        raise ToolRejectedError(SHAPE_MESSAGE) from None

    return required


def to_profile(data):

    # Shape frozen in core GET /internal/v1/profile and /documents (plan 2.2)
    try:
        fields = {}
        for name, item in data["fields"].items():
            fields[name] = FieldValue(value=item["value"], source=item["source"])

        profile = CitizenProfile(fields=fields)

    except (KeyError, AttributeError, TypeError, ValidationError):
        raise ToolRejectedError(SHAPE_MESSAGE) from None

    return profile


def to_documents(data):

    # Shape frozen in core GET /internal/v1/profile and /documents (plan 2.2)
    try:
        documents = []
        for item in data["documents"]:
            documents.append(
                DocumentStatus(document_id=item["document_id"], document_type=item["document_type"], review_status=item["review_status"])
            )

    except (KeyError, AttributeError, TypeError, ValidationError):
        raise ToolRejectedError(SHAPE_MESSAGE) from None

    return documents


def to_draft_result(data):

    # Shape frozen in core /internal/v1/drafts (plan 2.2)
    try:
        errors = []
        for item in data.get("validation_errors", []):
            errors.append(FieldError(field=item["field"], code=item["code"]))

        result = DraftResult(draft_id=data["draft_id"], status=data["status"], validation_errors=errors)

    except (KeyError, AttributeError, TypeError, ValidationError):
        raise ToolRejectedError(SHAPE_MESSAGE) from None

    return result


def to_draft(data):

    # Shape frozen in core /internal/v1/drafts (plan 2.2)
    try:
        values = {}
        for name, item in data["field_values"].items():
            values[name] = FieldValue(value=item["value"], source=item["source"])

        draft = ApplicationDraft(
            draft_id=data["draft_id"],
            form_id=data["form_id"],
            form_version=data["form_version"],
            status=data["status"],
            field_values=values,
        )

    except (KeyError, AttributeError, TypeError, ValidationError):
        raise ToolRejectedError(SHAPE_MESSAGE) from None

    return draft


def draft_arguments(draft):

    # Shape frozen in core /internal/v1/drafts (plan 2.2)
    values = {}
    for name, item in draft.field_values.items():
        values[name] = {"value": item.value, "source": item.source}

    arguments = {
        "form_id": draft.form_id,
        "form_version": draft.form_version,
        "field_values": values,
        "missing_fields": list(draft.missing_fields),
    }

    # A new draft has no ID yet
    if draft.draft_id is not None:
        arguments["draft_id"] = draft.draft_id

    return arguments


# Helper functions

def field_type(item):

    # Map the department's type and format to the agent's field type; anything else is rejected
    kind = item["type"]
    form = item.get("format")

    if form == "email" and kind == "string":
        return "email"
    if form == "phone" and kind == "string":
        return "phone"
    if kind == "date" and form in (None, "date"):
        return "date"
    if kind == "string" and form is None:
        return "string"

    raise ToolRejectedError(SHAPE_MESSAGE)
