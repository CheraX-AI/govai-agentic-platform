"""Tests for the Application Agent's review step: the draft card, choices, confirmation and changes; all data is synthetic."""

import pytest
from application_fakes import (
    EMAIL,
    FORM_ID,
    TITLE,
    FakeTools,
    make_draft,
    make_flow,
    make_form,
    make_provider,
)
from pydantic import ValidationError

from app.agents.application_agent.agent import ApplicationAgent
from app.agents.application_agent.ports import ToolRejectedError
from app.agents.application_agent.replies import (
    CHOICE_OPTIONS,
    CONSENT_OPTIONS,
    REVIEW_OPTIONS,
    WHICH_DETAIL_REPLY,
)
from app.agents.application_agent.schemas import ApplicationFlow, DraftResult, FormField

READY = DraftResult(draft_id="d1", status="ready_for_review")
MATCH = '{"decision":"match","service_id":"svc_tin"}'


# Builders

def review_form():

    # One confirmed profile field and two the citizen types
    fields = [
        FormField(name="full_name", label="Full name", type="string", required=True, source="profile"),
        FormField(name="district", label="District", type="string", required=True, source="citizen_input"),
        FormField(name="email", label="Email", type="email", required=True, source="citizen_input"),
    ]

    form = make_form(fields=fields)

    return form


def review_tools(save_results=(READY,), errors=None):

    draft = make_draft({"district": ("Testville", "citizen_input"), "email": (EMAIL, "citizen_input")})
    tools = FakeTools(forms={FORM_ID: review_form()}, drafts={"d1": draft}, save_results=save_results, errors=errors)

    return tools


def run(tools, message, flow=None, replies=()):

    provider = make_provider(replies)
    turn = ApplicationAgent(provider).handle(message, flow, tools, request_id="r1")

    return turn, provider


def review_stage():

    flow = make_flow(stage="review")

    return flow


# Reaching the review stage

def test_a_filled_draft_waits_for_review_with_a_card_and_choices():

    tools = review_tools()

    turn, _ = run(tools, "test.user@example.test", flow=make_flow(pending=("email",)))

    assert turn.outcome == "draft_ready"
    assert turn.flow.stage == "review" and turn.flow.draft_id == "d1"
    assert turn.options == list(REVIEW_OPTIONS)
    assert turn.card.draft_id == "d1" and turn.card.title == TITLE
    assert [field.label for field in turn.card.fields] == ["Full name", "District", "Email"]


def test_the_card_never_holds_a_value():

    turn, _ = run(review_tools(), "test.user@example.test", flow=make_flow(pending=("email",)))

    card = turn.card.model_dump_json()
    assert "Testville" not in card
    assert "example.test" not in card


def test_a_review_flow_needs_a_draft():

    with pytest.raises(ValidationError):
        ApplicationFlow(form_id=FORM_ID, form_version="1.0", stage="review")


# Confirming

@pytest.mark.parametrize("message", ["Confirm application", "yes", "looks good"])
def test_a_confirmation_marks_the_draft_reviewed(message):

    tools = review_tools()

    turn, provider = run(tools, message, flow=review_stage())

    assert turn.outcome == "confirmed"
    assert turn.flow is None
    assert turn.card.draft_id == "d1"
    assert tools.called("review_application_draft")[0][1] == ("d1",)
    assert tools.called("save_application_draft") == []
    assert provider.chat_model.received == []


def test_a_refused_confirmation_shows_the_current_draft_again():

    tools = review_tools(errors={"review_application_draft": ToolRejectedError("draft_conflict")})

    turn, _ = run(tools, "Confirm application", flow=review_stage())

    assert turn.outcome == "draft_ready"
    assert turn.flow.stage == "review"
    assert len(tools.called("save_application_draft")) == 1


# Changing a detail

def test_edit_without_a_detail_offers_the_details_that_can_change():

    tools = review_tools()

    turn, provider = run(tools, "Edit a detail", flow=review_stage())

    assert turn.outcome == "which_detail"
    assert turn.reply == WHICH_DETAIL_REPLY
    assert turn.options == ["District", "Email"]
    assert turn.flow.stage == "review"
    assert tools.called("save_application_draft") == []
    assert provider.chat_model.received == []


def test_a_named_detail_without_a_value_is_asked_for():

    tools = review_tools()

    turn, provider = run(tools, "District", flow=review_stage())

    assert turn.outcome == "edit_value"
    assert turn.flow.stage == "fields" and turn.flow.pending_fields == ["district"]
    assert "District" in turn.reply
    assert provider.chat_model.received == []


def test_a_named_detail_with_its_value_is_saved_and_reviewed_again():

    tools = review_tools()

    turn, _ = run(tools, "change my district to Sampletown", flow=review_stage(), replies=('{"district": "Sampletown"}',))

    saved = tools.saved[-1].field_values
    assert saved["district"].value == "Sampletown" and saved["district"].source == "citizen_input"
    assert saved["email"].value == EMAIL
    assert turn.outcome == "draft_ready"
    assert turn.flow.stage == "review"


def test_the_new_value_asked_for_replaces_the_old_one():

    tools = review_tools()
    flow = make_flow(pending=("district",))

    turn, _ = run(tools, "Sampletown", flow=flow, replies=('{"district": "Sampletown"}',))

    assert tools.saved[-1].field_values["district"].value == "Sampletown"
    assert turn.outcome == "draft_ready"


def test_a_confirmed_document_detail_cannot_change_here():

    tools = review_tools()

    turn, provider = run(tools, "change my full name", flow=review_stage())

    assert turn.outcome == "locked_detail"
    assert "Full name" in turn.reply and "Wallet" in turn.reply
    assert turn.options == list(REVIEW_OPTIONS)
    assert tools.called("save_application_draft") == []
    assert provider.chat_model.received == []


def test_an_unclear_reply_asks_for_review_again():

    turn, _ = run(review_tools(), "show me again", flow=review_stage())

    assert turn.outcome == "review"
    assert turn.options == list(REVIEW_OPTIONS)
    assert turn.flow.stage == "review"
    # The draft is shown again
    assert turn.card.draft_id == "d1"


def test_cancel_stops_the_review():

    turn, _ = run(review_tools(), "Cancel application", flow=review_stage())

    assert turn.outcome == "cancelled"
    assert turn.flow is None


# Choices on the earlier stages

def test_the_consent_question_offers_yes_and_no():

    turn, _ = run(FakeTools(), "I want a TIN", replies=(MATCH,))

    assert turn.outcome == "consent"
    assert turn.options == list(CONSENT_OPTIONS)


def test_every_offered_label_is_read_as_its_answer():

    from app.agents.application_agent.choices import (
        is_cancel,
        read_choice,
        read_consent,
        read_review,
    )

    assert read_consent(CONSENT_OPTIONS[0]) is True and read_consent(CONSENT_OPTIONS[1]) is False
    assert read_choice(CHOICE_OPTIONS[0]) == "upload" and read_choice(CHOICE_OPTIONS[1]) == "type"
    assert read_review(REVIEW_OPTIONS[0]) == "confirm" and read_review(REVIEW_OPTIONS[1]) == "edit"
    assert is_cancel(REVIEW_OPTIONS[2])


def test_more_than_six_details_offer_the_first_six_and_allow_typing():

    from app.agents.application_agent.replies import detail_options

    labels = ["Nationality", "Preferred language", "Address line 1", "District", "Province", "Mobile number", "Email"]

    assert detail_options(labels) == tuple(labels[:6])
    assert detail_options(["District"]) == ()
    assert "type its name" in WHICH_DETAIL_REPLY
