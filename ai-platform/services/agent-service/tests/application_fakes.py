"""Shared fakes and builders for the Application Agent tests; all data is synthetic."""

from helpers import make_settings
from langchain_core.language_models.fake_chat_models import FakeListChatModel
from pydantic import Field

from app.agents.application_agent.ports import ToolRejectedError
from app.agents.application_agent.schemas import (
    ApplicationDraft,
    ApplicationFlow,
    ApplicationForm,
    CitizenProfile,
    DepartmentService,
    DocumentStatus,
    DraftResult,
    FieldValue,
    FormField,
    RequiredDocument,
)
from app.llm.provider import LLMProvider

FORM_ID = "demo_tin_registration"
SERVICE_ID = "svc_tin"
TITLE = "Demo TIN registration"
TICKET = "ticket-synthetic-123"
EMAIL = "a.citizen@example.test"
PROFILE_VALUES = {
    "full_name": "Test Citizen",
    "nic_number": "000000000V",
    "date_of_birth": "1990-05-17",
}


# Fakes

class RecordingChatModel(FakeListChatModel):
    """A fake chat model that keeps the messages of each call, or times out when told to."""

    received: list = Field(default_factory=list)
    fail: bool = False

    def invoke(self, messages, config=None, **kwargs):

        self.received.append(messages)
        if self.fail:
            raise TimeoutError("synthetic timeout")

        return super().invoke(messages, config=config, **kwargs)


class FakeTools:
    """ApplicationTools with canned data; records every call as (name, args, request_id, time_left)."""

    def __init__(self, services=None, forms=None, required=None, profile=None, documents=None, drafts=None, save_results=None, errors=None):

        self.services = services if services is not None else [make_service()]
        self.forms = forms if forms is not None else {FORM_ID: make_form()}
        self.required = required if required is not None else make_required()
        self.profile = profile if profile is not None else make_profile()
        self.documents = documents if documents is not None else make_documents()
        self.drafts = drafts if drafts is not None else {}
        self.save_results = list(save_results) if save_results else []
        self.errors = errors or {}
        self.calls = []
        self.saved = []

    def list_department_services(self, request_id=None, time_left=None):

        self.record("list_department_services", (), request_id, time_left)

        return self.services

    def get_application_form(self, form_id, request_id=None, time_left=None):

        self.record("get_application_form", (form_id,), request_id, time_left)

        return self.forms[form_id]

    def get_required_documents(self, form_id, request_id=None, time_left=None):

        self.record("get_required_documents", (form_id,), request_id, time_left)

        return self.required

    def get_citizen_profile(self, request_id=None, time_left=None):

        self.record("get_citizen_profile", (), request_id, time_left)

        return self.profile

    def get_citizen_documents(self, request_id=None, time_left=None):

        self.record("get_citizen_documents", (), request_id, time_left)

        return self.documents

    def save_application_draft(self, draft, request_id=None, time_left=None):

        self.record("save_application_draft", (draft,), request_id, time_left)
        self.saved.append(draft)

        # Canned results in turn, then an incomplete draft
        result = DraftResult(draft_id="d1", status="incomplete")
        if self.save_results:
            result = self.save_results.pop(0)
        self.keep_draft(draft, result)

        return result

    def get_application_draft(self, draft_id, request_id=None, time_left=None):

        self.record("get_application_draft", (draft_id,), request_id, time_left)

        if draft_id not in self.drafts:
            raise ToolRejectedError("draft not found")

        return self.drafts[draft_id]

    def review_application_draft(self, draft_id, request_id=None, time_left=None):

        self.record("review_application_draft", (draft_id,), request_id, time_left)

        return DraftResult(draft_id=draft_id, status="reviewed")

    # Test controls

    def keep_draft(self, draft, result):
        """Store the saved draft like core: one found by its form keeps the typed values the save does not send."""

        values = dict(draft.field_values)
        earlier = self.drafts.get(result.draft_id)
        if not draft.draft_id and earlier is not None and earlier.form_id == draft.form_id:
            for name, value in earlier.field_values.items():
                if name not in values and value.source == "citizen_input":
                    values[name] = value

        self.drafts[result.draft_id] = ApplicationDraft(
            draft_id=result.draft_id,
            form_id=draft.form_id,
            form_version=draft.form_version,
            status=result.status,
            field_values=values,
        )

    def called(self, name):
        """The recorded calls of one method."""

        found = []
        for call in self.calls:
            if call[0] == name:
                found.append(call)

        return found

    def record(self, name, arguments, request_id, time_left):

        # Record first, so a failing call is still counted
        self.calls.append((name, arguments, request_id, time_left))
        error = self.errors.get(name)
        if error is not None:
            raise error


class FakeAgent:
    """Records handle() calls and returns the given turn, or raises the given error."""

    def __init__(self, turn=None, error=None):

        self.turn = turn
        self.error = error
        self.calls = []

    def handle(self, message, flow, tools, deadline=None, request_id=None):

        self.calls.append({"message": message, "flow": flow, "tools": tools, "deadline": deadline, "request_id": request_id})
        if self.error is not None:
            raise self.error

        return self.turn


# Builders

def make_service(service_id=SERVICE_ID, form_id=FORM_ID, title="TIN registration"):

    service = DepartmentService(service_id=service_id, title=title, form_id=form_id)

    return service


def make_form(version="1.0", fields=None, form_id=FORM_ID, title=TITLE):

    # The default fields: three from the profile, a required email and an optional phone
    if fields is None:
        fields = [
            FormField(name="full_name", label="full name", type="string", required=True, source="profile"),
            FormField(name="nic_number", label="NIC number", type="string", required=True, source="profile"),
            FormField(name="date_of_birth", label="date of birth", type="date", required=True, source="profile"),
            FormField(name="email", label="email address", type="email", required=True, source="citizen_input"),
            FormField(name="phone", label="phone number", type="phone", required=False, source="citizen_input"),
        ]

    form = ApplicationForm(form_id=form_id, version=version, title=title, fields=fields)

    return form


def make_profile(source="profile", **overrides):

    # Confirmed profile values; an override of None removes that field
    values = dict(PROFILE_VALUES)
    values.update(overrides)

    fields = {}
    for name, value in values.items():
        if value is not None:
            fields[name] = FieldValue(value=value, source=source)

    profile = CitizenProfile(fields=fields)

    return profile


def make_document_profile(**overrides):

    # Like make_profile, but every value came from a confirmed document
    profile = make_profile(source="document", **overrides)

    return profile


def make_required(types=("nic",)):

    required = []
    for document_type in types:
        required.append(RequiredDocument(document_type=document_type, required=True))

    return required


def make_documents(status="confirmed", types=("nic",)):

    documents = []
    for number, document_type in enumerate(types, start=1):
        documents.append(DocumentStatus(document_id=f"doc{number}", document_type=document_type, review_status=status))

    return documents


def make_flow(pending=("email",), draft_id="d1", version="1.0", form_id=FORM_ID, stage="fields", consent=True, manual=False):

    # Only the fields stage has pending fields
    names = list(pending) if stage == "fields" else []
    flow = ApplicationFlow(form_id=form_id, form_version=version, draft_id=draft_id, stage=stage, consent=consent, manual=manual, pending_fields=names)

    return flow


def make_draft(values=None, form_id=FORM_ID, version="1.0", draft_id="d1"):

    # values is {name: (value, source)}
    field_values = {}
    for name, (value, source) in (values or {}).items():
        field_values[name] = FieldValue(value=value, source=source)

    draft = ApplicationDraft(draft_id=draft_id, form_id=form_id, form_version=version, status="incomplete", field_values=field_values)

    return draft


def make_provider(replies=(), fail=False):

    chat_model = RecordingChatModel(responses=list(replies) or ["{}"], received=[], fail=fail)
    provider = LLMProvider(chat_model=chat_model, settings=make_settings())

    return provider
