"""Contract tests: the profile and document JSON core-service will serve is what the Application Agent reads."""

import pytest

from app.agents.application_agent.mapping import map_form, unconfirmed_documents
from app.agents.application_agent.ports import ToolRejectedError
from app.agents.application_agent.schemas import (
    ApplicationForm,
    DocumentStatus,
    FormField,
    RequiredDocument,
)
from app.tools.mcp_shapes import to_documents, to_profile

DOCUMENT_ID = "0b6f1f64-3c3e-4d7a-9a52-6a1c2f3d4e5f"
EMAIL = "a.citizen@example.test"

# Demo department form as of 2026-12-13, built here because the live form has no source yet
FORM_FIELDS = (
    ("full_name", "Full name", "string", True, "profile"),
    ("nic_number", "NIC number", "string", True, "profile"),
    ("date_of_birth", "Date of birth", "date", True, "profile"),
    ("gender", "Gender", "string", True, "profile"),
    ("address_line_1", "Address line 1", "string", True, "profile"),
    ("address_line_2", "Address line 2", "string", False, "profile"),
    ("mobile_number", "Mobile number", "phone", True, "citizen_input"),
    ("email", "Email", "email", True, "account"),
)

CORE_PROFILE_JSON = {
    "fields": {
        "full_name": {"value": "Test Citizen Sample", "source": "profile"},
        "nic_number": {"value": "199013700000", "source": "profile"},
        "date_of_birth": {"value": "1990-05-16", "source": "profile"},
        "gender": {"value": "male", "source": "profile"},
        "address_line_1": {"value": "No 12, Temple Road", "source": "profile"},
        "email": {"value": EMAIL, "source": "account"},
    }
}


def make_form():

    fields = []
    for name, label, field_type, required, source in FORM_FIELDS:
        fields.append(FormField(name=name, label=label, type=field_type, required=required, source=source))

    form = ApplicationForm(form_id="demo_tin_registration", version="1", title="Demo TIN registration", fields=fields)

    return form


def test_core_profile_json_is_read_by_to_profile():

    profile = to_profile(CORE_PROFILE_JSON)

    assert profile.fields["full_name"].value == "Test Citizen Sample"
    assert profile.fields["full_name"].source == "profile"
    assert profile.fields["nic_number"].source == "profile"
    assert profile.fields["email"].source == "account"
    assert profile.fields["email"].value == EMAIL


def test_core_documents_json_is_read_by_to_documents():

    data = {"documents": [{"document_id": DOCUMENT_ID, "document_type": "nic", "review_status": "confirmed"}]}

    documents = to_documents(data)

    assert len(documents) == 1
    assert documents[0].document_id == DOCUMENT_ID
    assert documents[0].document_type == "nic"
    assert documents[0].review_status == "confirmed"


def test_confirmed_nic_fills_profile_fields():

    mapping = map_form(make_form(), to_profile(CORE_PROFILE_JSON))

    for name in ("full_name", "nic_number", "date_of_birth", "gender", "address_line_1"):
        assert mapping.filled[name].source == "profile"

    # address_line_2 is optional and absent, so it is in neither list
    assert "address_line_2" not in mapping.filled
    assert "address_line_2" not in mapping.missing_profile
    assert all(field.name != "address_line_2" for field in mapping.missing_input)
    assert mapping.missing_profile == []


def test_typed_fields_are_asked():

    mapping = map_form(make_form(), to_profile(CORE_PROFILE_JSON))

    assert [field.name for field in mapping.missing_input] == ["mobile_number"]
    assert mapping.filled["email"].source == "account"


def test_confirmed_review_status_counts():

    required = [RequiredDocument(document_type="nic", required=True)]
    confirmed = DocumentStatus(document_id=DOCUMENT_ID, document_type="nic", review_status="confirmed")
    waiting = DocumentStatus(document_id=DOCUMENT_ID, document_type="nic", review_status="awaiting_review")

    assert unconfirmed_documents(required, [confirmed]) == []
    assert unconfirmed_documents(required, [waiting]) == ["nic"]


@pytest.mark.parametrize("origin", ["ocr_label", "model"])
def test_extraction_candidates_never_reach_the_agent(origin):

    stored = {"fields": {"full_name": {"value": "Test Citizen Sample", "source": origin}}}

    with pytest.raises(ToolRejectedError):
        to_profile(stored)


def test_confirmed_document_values_reach_the_agent():

    stored = {"fields": {"full_name": {"value": "Test Citizen Sample", "source": "document"}}}

    assert to_profile(stored).fields["full_name"].source == "document"
