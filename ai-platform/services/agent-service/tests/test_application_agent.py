"""Tests for ApplicationAgent.handle with fake tools and a fake chat model."""

import pytest
from application_fakes import (
    EMAIL,
    FORM_ID,
    TITLE,
    FakeTools,
    make_document_profile,
    make_documents,
    make_draft,
    make_flow,
    make_form,
    make_profile,
    make_provider,
    make_required,
    make_service,
)

from app.agents.application_agent.agent import SAVE_RESERVE_SECONDS, ApplicationAgent
from app.agents.application_agent.choices import UPLOAD_DONE_MESSAGE
from app.agents.application_agent.ports import ToolRejectedError, ToolUnavailableError
from app.agents.application_agent.replies import (
    CONSENT_AGAIN_REPLY,
    NO_SUCH_SERVICE_REPLY,
    WHICH_SERVICE_OPEN_REPLY,
    ask_fields_reply,
    consent_needed_reply,
    consent_reply,
    retry_fields_reply,
)
from app.agents.application_agent.schemas import (
    ApplicationFlow,
    DraftResult,
    FieldError,
    FormField,
    RequiredDocument,
)
from app.deadline import Deadline
from app.llm.exceptions import LLMError

MATCH = '{"decision":"match","service_id":"svc_tin"}'
NONE = '{"decision":"none","service_id":null}'
AMBIGUOUS = '{"decision":"ambiguous","service_id":null}'
READY = DraftResult(draft_id="d1", status="ready_for_review")
INCOMPLETE = DraftResult(draft_id="d1", status="incomplete")
IDENTITY_VALUES = ("Test Citizen", "000000000V", "1990-05-17")


# Fakes

class FakeClock:
    """A clock that does not move."""

    def __init__(self):

        self.now = 100.0

    def __call__(self):

        return self.now


# Builders

def run(tools, message="I want a TIN", flow=None, replies=(MATCH,), deadline=None, fail=False):

    # One turn with the model giving the replies; returns the agent's provider too
    provider = make_provider(replies, fail=fail)
    turn = ApplicationAgent(provider).handle(message, flow, tools, deadline=deadline, request_id="r1")

    return turn, provider


def make_services(count):

    services = []
    for number in range(count):
        services.append(make_service(f"svc_{number}", f"form_{number}", f"Service {number}"))

    return services


def typed_form(count):

    fields = []
    for number in range(count):
        letter = chr(ord("a") + number)
        fields.append(FormField(name=f"field_{letter}", label=f"label {letter}", type="string", required=True, source="citizen_input"))

    form = make_form(fields=fields)

    return form


def phone_required_form():

    form = make_form()
    fields = []
    for field in form.fields:
        if field.name == "phone":
            field = field.model_copy(update={"required": True})
        fields.append(field)

    return make_form(fields=fields)


# Start of a turn

def test_turn_without_enough_time_calls_no_tool():

    tools = FakeTools()

    with pytest.raises(ToolUnavailableError):
        run(tools, deadline=Deadline(5))

    assert tools.calls == []


def test_no_services_means_no_service_and_no_model_call():

    turn, provider = run(FakeTools(services=[]))

    assert turn.outcome == "no_service"
    assert turn.reply == NO_SUCH_SERVICE_REPLY
    assert provider.chat_model.received == []


def test_model_none_means_no_service():

    turn, _ = run(FakeTools(), replies=[NONE])

    assert turn.outcome == "no_service"


def test_ambiguous_with_two_services_lists_both_titles():

    tools = FakeTools(services=make_services(2))

    turn, _ = run(tools, replies=[AMBIGUOUS])

    assert turn.outcome == "which_service"
    assert "Service 0" in turn.reply
    assert "Service 1" in turn.reply


def test_ambiguous_with_seven_services_asks_openly():

    tools = FakeTools(services=make_services(7))

    turn, _ = run(tools, replies=[AMBIGUOUS])

    assert turn.outcome == "which_service"
    assert turn.reply == WHICH_SERVICE_OPEN_REPLY


def test_invalid_model_json_is_handled_as_ambiguous():

    turn, _ = run(FakeTools(), replies=["not json"])

    assert turn.outcome == "which_service"


# Consent and documents

def consent_flow(**changes):

    flow = make_flow(stage="consent", draft_id=None, consent=None, **changes)

    return flow


def test_first_turn_asks_consent_without_reading_saved_details():

    tools = FakeTools()

    turn, _ = run(tools)

    assert turn.outcome == "consent"
    assert turn.reply == consent_reply(TITLE)
    assert turn.flow.stage == "consent"
    assert tools.called("get_citizen_profile") == []
    assert tools.called("get_citizen_documents") == []
    assert tools.called("save_application_draft") == []


def test_consent_yes_fills_from_the_profile_and_asks_for_the_email():

    tools = FakeTools(save_results=[INCOMPLETE])

    turn, _ = run(tools, message="yes", flow=consent_flow(), replies=())

    assert turn.outcome == "asked"
    assert turn.reply == ask_fields_reply(TITLE, ["email address"])
    assert turn.flow == ApplicationFlow(form_id=FORM_ID, form_version="1.0", draft_id="d1", stage="fields", consent=True, pending_fields=["email"])
    assert turn.draft_id == "d1"
    saved = tools.saved[0]
    assert sorted(saved.field_values) == ["date_of_birth", "full_name", "nic_number"]
    assert saved.missing_fields == ["email"]
    assert saved.draft_id is None
    for value in IDENTITY_VALUES:
        assert value not in turn.reply


def test_new_application_keeps_typed_values_of_the_earlier_draft():

    # An earlier application of the same form left a typed email in the citizen's draft
    earlier = make_draft({"email": (EMAIL, "citizen_input")})
    tools = FakeTools(drafts={"d1": earlier}, save_results=[READY])

    turn, _ = run(tools, message="yes", flow=consent_flow(), replies=())

    # core reused the draft and kept the email, so it is not asked again and the draft is shown for review
    assert tools.saved[0].draft_id is None
    assert "email" not in tools.saved[0].field_values
    assert tools.drafts["d1"].field_values["email"].value == EMAIL
    assert turn.outcome == "draft_ready"
    assert turn.flow.stage == "review"
    assert EMAIL not in turn.reply


def test_new_application_without_an_earlier_draft_asks_as_before():

    tools = FakeTools(save_results=[INCOMPLETE])

    turn, _ = run(tools, message="yes", flow=consent_flow(), replies=())

    # The draft read after the save holds no typed value, so the email is still asked
    assert turn.outcome == "asked"
    assert turn.flow.pending_fields == ["email"]
    assert len(tools.called("get_application_draft")) == 1


def test_named_draft_is_not_read_again_after_the_save():

    tools = FakeTools(drafts={"d1": make_draft()}, save_results=[INCOMPLETE])

    run(tools, message="nothing useful", flow=make_flow(), replies=('{}',))

    # Only the read before the save; a named draft holds exactly what was sent
    assert len(tools.called("get_application_draft")) == 1


def test_consent_no_reads_nothing_and_asks_every_field():

    tools = FakeTools()

    turn, _ = run(tools, message="no", flow=consent_flow(), replies=())

    assert turn.outcome == "consent"
    assert turn.reply == consent_needed_reply(TITLE)
    assert tools.called("get_citizen_profile") == []
    assert tools.called("get_citizen_documents") == []

    typed = FakeTools(forms={FORM_ID: typed_form(2)})

    turn, _ = run(typed, message="no", flow=consent_flow(), replies=())

    assert turn.outcome == "asked"
    assert turn.flow.manual is True
    assert typed.called("get_citizen_profile") == []


def test_unclear_consent_is_asked_again_without_tools():

    tools = FakeTools()

    turn, _ = run(tools, message="maybe later", flow=consent_flow(), replies=())

    assert turn.outcome == "consent"
    assert turn.reply == CONSENT_AGAIN_REPLY
    assert tools.calls == []


def test_unconfirmed_nic_offers_upload_or_type():

    required = [RequiredDocument(document_type="nic", required=True, title="National Identity Card")]
    tools = FakeTools(forms={FORM_ID: typed_form(2)}, required=required, documents=make_documents(status="pending"))

    turn, _ = run(tools, message="yes", flow=consent_flow(), replies=())

    assert turn.outcome == "choice"
    assert "National Identity Card" in turn.reply
    assert turn.flow.stage == "choice"
    assert tools.called("save_application_draft") == []


def test_untitled_document_is_named_by_its_type():

    tools = FakeTools(forms={FORM_ID: typed_form(2)}, required=make_required(("birth_certificate",)), documents=[])

    turn, _ = run(tools, message="yes", flow=consent_flow(), replies=())

    assert turn.outcome == "choice"
    assert "birth certificate" in turn.reply


def test_profile_without_nic_number_needs_a_review():

    tools = FakeTools(profile=make_profile(nic_number=None))

    turn, _ = run(tools, message="yes", flow=consent_flow(), replies=())

    assert turn.outcome == "profile_review"
    assert tools.saved == []


def test_choice_type_asks_the_fields():

    tools = FakeTools(forms={FORM_ID: typed_form(2)}, documents=make_documents(status="pending"))

    turn, _ = run(tools, message="type", flow=make_flow(stage="choice", draft_id=None), replies=())

    assert turn.outcome == "asked"
    assert turn.flow.manual is True


def test_choice_upload_shows_the_steps():

    tools = FakeTools(forms={FORM_ID: typed_form(2)}, documents=make_documents(status="pending"))

    turn, _ = run(tools, message="upload", flow=make_flow(stage="choice"), replies=())

    assert turn.outcome == "upload_wait"
    assert turn.flow.stage == "upload"


def test_unclear_choice_is_asked_again():

    tools = FakeTools()

    turn, _ = run(tools, message="hmm", flow=make_flow(stage="choice"), replies=())

    assert turn.outcome == "choice"
    assert tools.calls == []


def test_upload_done_with_confirmed_document_fills_the_form():

    tools = FakeTools(save_results=[INCOMPLETE])

    turn, _ = run(tools, message="done", flow=make_flow(stage="upload", draft_id=None), replies=())

    assert turn.outcome == "asked"
    assert turn.flow.pending_fields == ["email"]


def test_upload_done_without_document_says_not_yet():

    tools = FakeTools(forms={FORM_ID: typed_form(2)}, documents=make_documents(status="pending"))

    turn, _ = run(tools, message="done", flow=make_flow(stage="upload"), replies=())

    assert turn.outcome == "upload_wait"
    assert turn.reply.startswith("I can't see confirmed")


def test_upload_notice_without_an_application_needs_no_call():

    tools = FakeTools()

    turn, _ = run(tools, message=UPLOAD_DONE_MESSAGE, flow=None, replies=())

    assert turn.outcome == "upload_saved"
    assert turn.flow is None
    assert tools.calls == []


def test_upload_done_notice_at_the_upload_stage_fills_the_form():

    tools = FakeTools(save_results=[INCOMPLETE])

    turn, _ = run(tools, message=UPLOAD_DONE_MESSAGE, flow=make_flow(stage="upload", draft_id=None), replies=())

    assert turn.outcome == "asked"
    assert turn.flow.pending_fields == ["email"]


def test_upload_done_notice_at_the_choice_stage_fills_the_form():

    tools = FakeTools(save_results=[INCOMPLETE])

    turn, _ = run(tools, message=UPLOAD_DONE_MESSAGE, flow=make_flow(stage="choice", draft_id=None), replies=())

    assert turn.outcome == "asked"
    assert turn.flow.stage == "fields"


def test_upload_done_notice_at_the_fields_stage_is_not_an_answer():

    tools = FakeTools(save_results=[INCOMPLETE], drafts={"d1": make_draft()})

    turn, _ = run(tools, message=UPLOAD_DONE_MESSAGE, flow=make_flow(stage="fields"), replies=())

    assert turn.outcome == "asked"
    assert turn.flow.pending_fields == ["email"]
    assert turn.reply == ask_fields_reply(TITLE, ["email address"])


def test_upload_pending_reply_points_to_the_attach_button_and_wallet():

    tools = FakeTools(forms={FORM_ID: typed_form(2)}, documents=make_documents(status="pending"))

    turn, _ = run(tools, message="done", flow=make_flow(stage="upload"), replies=())

    assert "attach button" in turn.reply
    assert "Wallet" in turn.reply


def test_cancel_ends_the_flow():

    tools = FakeTools()

    for stage in ("consent", "choice", "upload", "fields"):
        turn, _ = run(tools, message="cancel", flow=make_flow(stage=stage), replies=())

        assert turn.outcome == "cancelled"
        assert turn.flow is None

    assert tools.calls == []


def test_document_profile_fills_citizen_input_fields():

    fields = [
        FormField(name="full_name", label="full name", type="string", required=True, source="citizen_input"),
        FormField(name="nic_number", label="NIC number", type="string", required=True, source="citizen_input"),
        FormField(name="email", label="email address", type="email", required=True, source="account"),
    ]
    tools = FakeTools(forms={FORM_ID: make_form(fields=fields)}, profile=make_document_profile(), save_results=[INCOMPLETE])

    turn, _ = run(tools, message="yes", flow=consent_flow(), replies=())

    saved = tools.saved[0]
    assert saved.field_values["full_name"].source == "document"
    assert saved.field_values["nic_number"].source == "document"
    assert turn.outcome == "asked"
    assert turn.flow.pending_fields == ["email"]


# Continuing a flow

def test_typed_email_finishes_the_draft_without_a_model_call():

    tools = FakeTools(drafts={"d1": make_draft()}, save_results=[READY])

    turn, provider = run(tools, message=f"my email is {EMAIL}", flow=make_flow())

    assert turn.outcome == "draft_ready"
    # The citizen now checks the draft; the flow waits in the review stage
    assert turn.flow.stage == "review"
    assert turn.flow.draft_id == "d1"
    assert provider.chat_model.received == []
    saved = tools.saved[0]
    assert saved.field_values["email"].value == EMAIL
    assert saved.field_values["email"].source == "citizen_input"
    assert saved.missing_fields == []
    assert saved.draft_id == "d1"
    assert tools.called("list_department_services") == []


def test_incomplete_save_after_the_last_answer_is_draft_saved():

    tools = FakeTools(drafts={"d1": make_draft()}, save_results=[INCOMPLETE])

    turn, _ = run(tools, message=f"my email is {EMAIL}", flow=make_flow())

    assert turn.outcome == "draft_saved"
    assert turn.flow is None


def test_core_refusing_the_typed_email_asks_again():

    refused = DraftResult(draft_id="d1", status="incomplete", validation_errors=[FieldError(field="email", code="invalid_format")])
    tools = FakeTools(drafts={"d1": make_draft()}, save_results=[refused])

    turn, _ = run(tools, message=f"my email is {EMAIL}", flow=make_flow())

    assert turn.outcome == "retry"
    assert turn.reply == retry_fields_reply(TITLE, ["email address"])
    assert turn.flow.pending_fields == ["email"]


def test_core_refusing_a_profile_field_needs_a_review():

    refused = DraftResult(draft_id="d1", status="incomplete", validation_errors=[FieldError(field="nic_number", code="invalid_format")])
    tools = FakeTools(save_results=[refused])

    turn, _ = run(tools, message="yes", flow=consent_flow(), replies=())

    assert turn.outcome == "profile_review"
    assert turn.draft_id == "d1"


# No answer

def test_no_answer_and_no_other_service_asks_again():

    tools = FakeTools(drafts={"d1": make_draft()})

    turn, _ = run(tools, message="which documents do I need?", flow=make_flow(), replies=[NONE])

    assert turn.outcome == "asked"
    assert turn.flow.pending_fields == ["email"]
    assert len(tools.called("list_department_services")) == 1


def test_no_answer_and_another_service_starts_that_form():

    services = [make_service(), make_service("svc_other", "other_form", "Other service")]
    forms = {FORM_ID: make_form(), "other_form": make_form(form_id="other_form", title="Other form")}
    tools = FakeTools(services=services, forms=forms, drafts={"d1": make_draft()})

    turn, _ = run(tools, message="I want the other service", flow=make_flow(), replies=['{"decision":"match","service_id":"svc_other"}'])

    assert tools.called("get_application_form")[-1][1] == ("other_form",)
    assert turn.outcome == "consent"
    assert turn.flow.form_id == "other_form"
    assert turn.flow.stage == "consent"


def test_changed_form_version_is_used_and_logged(caplog):

    caplog.set_level("INFO")
    tools = FakeTools(forms={FORM_ID: make_form(version="2.0")}, drafts={"d1": make_draft()}, save_results=[READY])

    turn, _ = run(tools, message=f"my email is {EMAIL}", flow=make_flow(version="1.0"))

    assert turn.outcome == "draft_ready"
    assert tools.saved[0].form_version == "2.0"
    assert "application form version changed" in caplog.text


# Questions and failures

def test_only_three_fields_are_asked_at_a_time():

    tools = FakeTools(forms={FORM_ID: typed_form(5)})

    turn, _ = run(tools, message="yes", flow=consent_flow(), replies=())

    assert turn.reply == ask_fields_reply(TITLE, ["label a", "label b", "label c"])
    assert turn.flow.pending_fields == ["field_a", "field_b", "field_c"]


def test_model_failure_on_service_choice_raises():

    with pytest.raises(LLMError):
        run(FakeTools(), fail=True)


def test_tool_error_is_passed_on():

    tools = FakeTools(errors={"get_citizen_profile": ToolRejectedError("x")})

    with pytest.raises(ToolRejectedError):
        run(tools, message="yes", flow=consent_flow(), replies=())


def test_every_tool_gets_the_time_left_minus_the_save_reserve():

    tools = FakeTools()

    run(tools, message="yes", flow=consent_flow(), replies=(), deadline=Deadline(20, clock=FakeClock()))

    assert len(tools.calls) > 0
    for call in tools.calls:
        assert call[3] == 20 - SAVE_RESERVE_SECONDS


# Carried values

def test_carried_email_is_kept_and_the_phone_added():

    tools = FakeTools(forms={FORM_ID: phone_required_form()}, drafts={"d1": make_draft({"email": (EMAIL, "citizen_input")})}, save_results=[READY])

    turn, _ = run(tools, message="my number is 0771234567", flow=make_flow(pending=("phone",)))

    saved = tools.saved[0]
    assert saved.field_values["email"].value == EMAIL
    assert saved.field_values["phone"].value == "0771234567"
    assert turn.outcome == "draft_ready"


def test_carried_invalid_email_is_dropped_and_asked_again():

    draft = make_draft({"email": ("not-an-email", "citizen_input")})
    tools = FakeTools(forms={FORM_ID: phone_required_form()}, drafts={"d1": draft})

    turn, _ = run(tools, message="my number is 0771234567", flow=make_flow(pending=("phone",)))

    assert "email" not in tools.saved[0].field_values
    assert turn.reply == ask_fields_reply(TITLE, ["email address"])
    assert turn.flow.pending_fields == ["email"]


# Logs

def test_logs_hold_no_personal_values(caplog):

    caplog.set_level("INFO")
    first = FakeTools(save_results=[INCOMPLETE])
    second = FakeTools(drafts={"d1": make_draft()}, save_results=[READY])

    run(first, message="yes", flow=consent_flow(), replies=())
    run(second, message=f"my email is {EMAIL}", flow=make_flow())

    for value in (EMAIL, "Test Citizen", "000000000V"):
        assert value not in caplog.text


# Typed answers and stale drafts

def test_field_answer_with_stop_is_not_a_cancel():

    tools = FakeTools(forms={FORM_ID: typed_form(1)}, drafts={"d1": make_draft()}, save_results=[READY])

    turn, _ = run(tools, message="12 Bus Stop Road", flow=make_flow(pending=("field_a",)), replies=['{"field_a": "12 Bus Stop Road"}'])

    assert turn.outcome != "cancelled"
    assert tools.saved[0].field_values["field_a"].value == "12 Bus Stop Road"


def test_missing_draft_starts_a_fresh_one():

    error = ToolRejectedError("x")
    error.code = "draft_not_found"
    tools = FakeTools(errors={"get_application_draft": error}, save_results=[READY])

    turn, _ = run(tools, message=f"my email is {EMAIL}", flow=make_flow())

    assert tools.saved[0].draft_id is None
    assert turn.outcome in ("draft_ready", "draft_saved")


def test_other_draft_errors_are_passed_on():

    tools = FakeTools(errors={"get_application_draft": ToolRejectedError("x")})

    with pytest.raises(ToolRejectedError):
        run(tools, message=f"my email is {EMAIL}", flow=make_flow())


@pytest.mark.parametrize("message", ["I'm not sure", "not ok", "I don't know", "are you sure?"])
def test_unsure_consent_reads_no_saved_details(message):

    tools = FakeTools()
    flow = make_flow(stage="consent", draft_id=None, consent=None)

    turn, _ = run(tools, message=message, flow=flow, replies=())

    assert turn.outcome == "consent"
    assert turn.reply == CONSENT_AGAIN_REPLY
    assert tools.calls == []
    assert turn.flow == flow
