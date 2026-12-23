"""Tests for app/tools/mcp_shapes.py: MCP results into agent models, and drafts into arguments."""

import pytest
from application_fakes import make_draft

from app.agents.application_agent.ports import ToolRejectedError
from app.agents.application_agent.schemas import DraftInput, FieldValue
from app.tools.mcp_shapes import (
    draft_arguments,
    to_documents,
    to_draft,
    to_draft_result,
    to_form,
    to_profile,
    to_required,
    to_services,
)

ENVELOPE = {"data_source": "department_http", "synthetic": True, "official_submission_supported": False}


def server_form(fields):

    form = {**ENVELOPE, "form_id": "demo_tin_registration", "version": "1.0", "title": "Demo TIN registration", "fields": fields}

    return form


def labelled(name="email", kind="string", form=None):

    field = {"name": name, "type": kind, "required": True, "label": "email address", "source": "citizen_input"}
    if form:
        field["format"] = form

    return field


# Form

def test_server_form_without_label_or_source_is_rejected():

    data = server_form([{"name": "full_name", "type": "string", "required": True}])

    with pytest.raises(ToolRejectedError):
        to_form(data)


def test_form_with_label_and_source_converts():

    form = to_form(server_form([labelled("full_name")]))

    assert form.form_id == "demo_tin_registration"
    assert form.fields[0].label == "email address"
    assert form.fields[0].source == "citizen_input"
    assert form.fields[0].type == "string"


def test_format_and_type_give_the_field_type():

    assert to_form(server_form([labelled(form="email")])).fields[0].type == "email"
    assert to_form(server_form([labelled("date_of_birth", "date")])).fields[0].type == "date"
    assert to_form(server_form([labelled("date_of_birth", "date", "date")])).fields[0].type == "date"
    assert to_form(server_form([labelled("phone", form="phone")])).fields[0].type == "phone"


@pytest.mark.parametrize("kind, form", [("number", None), ("string", "uri"), ("string", "date")])
def test_unknown_type_or_format_is_rejected(kind, form):

    with pytest.raises(ToolRejectedError):
        to_form(server_form([labelled("x", kind, form)]))


# Other results

def test_services_drop_the_form_version_and_envelope():

    data = {**ENVELOPE, "services": [{"service_id": "svc_tin", "form_id": "f1", "form_version": "1.0", "title": "TIN"}]}

    services = to_services(data)

    assert services[0].service_id == "svc_tin"
    assert services[0].form_id == "f1"
    assert not hasattr(services[0], "form_version")


def test_required_documents_keep_the_title():

    data = {**ENVELOPE, "form_id": "f1", "version": "1.0", "validation_rules": [], "required_documents": [{"document_type": "nic", "required": True, "title": "NIC"}]}

    required = to_required(data)

    assert required[0].document_type == "nic"
    assert required[0].title == "NIC"


def test_profile_converts():

    profile = to_profile({"fields": {"full_name": {"value": "Test Citizen", "source": "profile"}}})

    assert profile.fields["full_name"].value == "Test Citizen"
    assert profile.fields["full_name"].source == "profile"


def test_document_source_profile_converts():

    profile = to_profile({"fields": {"full_name": {"value": "Test Citizen", "source": "document"}}})

    assert profile.fields["full_name"].source == "document"


def test_documents_convert():

    documents = to_documents({"documents": [{"document_id": "doc1", "document_type": "nic", "review_status": "confirmed"}]})

    assert documents[0].review_status == "confirmed"


def test_draft_result_converts():

    result = to_draft_result({"draft_id": "d1", "status": "incomplete", "validation_errors": [{"field": "email", "code": "invalid_format"}]})

    assert result.draft_id == "d1"
    assert result.validation_errors[0].field == "email"


def test_draft_converts():

    data = {"draft_id": "d1", "form_id": "f1", "form_version": "1.0", "status": "incomplete", "field_values": {"email": {"value": "a.citizen@example.test", "source": "citizen_input"}}}

    draft = to_draft(data)

    assert draft.field_values["email"].source == "citizen_input"


# Arguments

def test_draft_arguments_leave_out_a_missing_draft_id():

    draft = DraftInput(form_id="f1", form_version="1.0", field_values={"email": FieldValue(value="a.citizen@example.test", source="citizen_input")}, missing_fields=[])

    arguments = draft_arguments(draft)

    assert "draft_id" not in arguments
    assert set(arguments) == {"form_id", "form_version", "field_values", "missing_fields"}
    assert arguments["field_values"]["email"] == {"value": "a.citizen@example.test", "source": "citizen_input"}


def test_draft_arguments_keep_a_draft_id():

    draft = DraftInput(form_id="f1", form_version="1.0", draft_id="d1")

    assert draft_arguments(draft)["draft_id"] == "d1"
    assert make_draft().draft_id == "d1"


# Errors

@pytest.mark.parametrize(
    "convert, data",
    [
        (to_services, {}),
        (to_form, {"form_id": "f1"}),
        (to_required, {}),
        (to_profile, {}),
        (to_documents, {}),
        (to_draft_result, {}),
        (to_draft, {}),
    ],
)
def test_missing_key_is_rejected(convert, data):

    with pytest.raises(ToolRejectedError):
        convert(data)
