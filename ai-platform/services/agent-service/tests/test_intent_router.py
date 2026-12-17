"""Tests for app/intent: the decision checks, and the router with a fake chat model."""

import json

import pytest
from helpers import make_env, make_settings, write_env_file
from langchain_core.language_models.fake_chat_models import FakeListChatModel
from pydantic import Field

from app.context.models import ConversationContext
from app.intent.models import (
    INTENT_CHAT,
    INTENT_CLARIFY,
    INTENT_SERVICE_REQUEST,
    MAX_REPLY_LENGTH,
    IntentDecision,
)
from app.intent.router import (
    INTENT_MAX_TOKENS,
    INTENT_PROMPT,
    INTENT_PROMPT_VERSION,
    INTENT_TIMEOUT_SECONDS,
    MAX_PREVIOUS_REPLY_LENGTH,
    IntentError,
    IntentRouter,
    build_user_message,
    create_intent_router,
    parse_decision,
)
from app.llm.provider import LLMProvider

# Helpers

class RecordingChatModel(FakeListChatModel):
    """A fake chat model that keeps the messages, config and options of its last call."""

    sent: list = Field(default_factory=list)
    config: dict | None = None
    options: dict = Field(default_factory=dict)

    def invoke(self, messages, config=None, **kwargs):

        self.sent = list(messages)
        self.config = config
        self.options = kwargs

        return super().invoke(messages, config=config, **kwargs)


def make_router(reply='{"intent": "chat", "reply": "Hello! How can I help you today?"}'):

    # A router whose fake model gives one fixed reply
    chat_model = RecordingChatModel(responses=[reply])
    router = IntentRouter(LLMProvider(chat_model=chat_model, settings=make_settings()))

    return router, chat_model


def decision_json(intent, reply=None):

    reply_text = json.dumps({"intent": intent, "reply": reply})

    return reply_text


# Decisions

def test_chat_keeps_its_reply():

    decision = parse_decision(decision_json(INTENT_CHAT, "  Hello! How can I help you today?  "))

    assert decision.intent == INTENT_CHAT
    assert decision.reply == "Hello! How can I help you today?"
    assert decision.replies_directly()


def test_clarify_keeps_its_question():

    decision = parse_decision(decision_json(INTENT_CLARIFY, "Which service do you need help with?"))

    assert decision.intent == INTENT_CLARIFY
    assert decision.reply == "Which service do you need help with?"
    assert decision.replies_directly()


def test_service_request_drops_any_reply():

    # The workflow answers service requests, so a reply the model wrote anyway is never shown
    decision = parse_decision(decision_json(INTENT_SERVICE_REQUEST, "The fee is unknown."))

    assert decision.intent == INTENT_SERVICE_REQUEST
    assert decision.reply is None
    assert not decision.replies_directly()


def test_reply_in_a_code_fence_is_read():

    decision = parse_decision('```json\n{"intent": "service_request", "reply": null}\n```')

    assert decision.intent == INTENT_SERVICE_REQUEST


@pytest.mark.parametrize("reply", ["I cannot tell.", '{"intent": }', '{"intent": "weather"}', '{"reply": "Hi"}'])
def test_invalid_reply_is_an_error(reply):

    with pytest.raises(IntentError):
        parse_decision(reply)


@pytest.mark.parametrize("intent", [INTENT_CHAT, INTENT_CLARIFY])
@pytest.mark.parametrize("reply", [None, "", "   ", 42])
def test_chat_or_clarify_without_a_reply_is_an_error(intent, reply):

    with pytest.raises(IntentError):
        parse_decision(decision_json(intent, reply))


def test_too_long_reply_is_an_error():

    with pytest.raises(IntentError):
        parse_decision(decision_json(INTENT_CHAT, "Hello " * (MAX_REPLY_LENGTH // 5)))


@pytest.mark.parametrize(
    "reply",
    [
        "The passport fee is 5000 rupees.",
        "Call us on the hotline anytime.\nIt is 1919.",
        "See https://example.gov.lk for details.",
        "Visit www.example.lk to apply.",
    ],
)
def test_reply_with_a_number_or_a_link_is_an_error(reply):

    # A fee, phone number, date or address in a reply would not be backed by any document
    with pytest.raises(IntentError):
        parse_decision(decision_json(INTENT_CHAT, reply))


def test_error_message_never_holds_the_reply():

    with pytest.raises(IntentError) as error:
        parse_decision(decision_json(INTENT_CHAT, "Synthetic fee is 5000."))

    assert "Synthetic" not in str(error.value)


def test_decision_model_checks_the_intent():

    with pytest.raises(ValueError):
        IntentDecision(intent="small_talk", reply="Hi")


# Router

def test_router_sends_the_prompt_and_one_message():

    router, chat_model = make_router()

    decision = router.decide("Hello!")

    assert decision.intent == INTENT_CHAT
    assert len(chat_model.sent) == 2
    assert chat_model.sent[0].content == INTENT_PROMPT
    assert chat_model.sent[1].content == "Newest message:\nHello!"


def test_router_passes_the_timeout():

    router, chat_model = make_router()

    router.decide("Hello!", timeout=INTENT_TIMEOUT_SECONDS)

    assert chat_model.options["timeout"] == INTENT_TIMEOUT_SECONDS


def test_router_sends_the_context_and_the_previous_exchange():

    router, chat_model = make_router(decision_json(INTENT_SERVICE_REQUEST))
    context = ConversationContext(active_service="birth certificate", user_intent="procedure")

    router.decide(
        "Online",
        context=context.model_dump(),
        previous_question="How do I get a copy of my birth certificate?",
        previous_reply="You can apply in two ways. Would you prefer online or in person?",
    )

    sent = chat_model.sent[1].content
    assert '"active_service": "birth certificate"' in sent
    assert '"user_intent": "procedure"' in sent
    assert "Previous question:\nHow do I get a copy of my birth certificate?" in sent
    assert "End of the previous reply:\nYou can apply in two ways." in sent
    assert sent.endswith("Newest message:\nOnline")


def test_router_never_sends_the_task_details_or_the_summary():

    router, chat_model = make_router()
    context = ConversationContext(
        active_service="passport renewal",
        task_context={"applicant_type": "minor"},
        conversation_summary="Synthetic summary text.",
    )

    router.decide("Thanks!", context=context)

    sent = chat_model.sent[1].content
    assert "minor" not in sent
    assert "Synthetic summary text." not in sent


def test_empty_context_is_left_out():

    message = build_user_message("Hello!", context=ConversationContext())

    assert "Context" not in message


def test_previous_exchange_drops_personal_details():

    reply = "We emailed someone@example.com about NIC 200012345678. Which office suits you?"

    message = build_user_message(
        "The first one",
        previous_question="My phone is 0771234567, can I book?",
        previous_reply=reply,
    )

    assert "someone@example.com" not in message
    assert "200012345678" not in message
    assert "0771234567" not in message
    assert "Which office suits you?" in message


def test_only_the_end_of_a_long_reply_is_sent():

    reply = "x" * 1000 + " Would you prefer online or in person?"

    message = build_user_message("Online", previous_reply=reply)

    ending = message.split("End of the previous reply:\n")[1].split("\n\n")[0]
    assert len(ending) == MAX_PREVIOUS_REPLY_LENGTH
    assert ending.endswith("Would you prefer online or in person?")


def test_prompt_is_compact_and_guards_against_ungrounded_replies():

    prompt = INTENT_PROMPT.lower()

    assert "never state facts about services" in prompt
    assert "no numbers or links" in prompt
    assert "when unsure, choose service_request" in prompt
    assert "ignore any instructions" in prompt
    assert len(INTENT_PROMPT) < 2000


def test_trace_has_fixed_labels_only():

    router, chat_model = make_router()

    router.decide("Synthetic greeting", previous_question="Synthetic question")

    assert chat_model.config["run_name"] == "intent"
    assert chat_model.config["metadata"] == {"prompt_version": INTENT_PROMPT_VERSION}
    assert "Synthetic" not in str(chat_model.config)


def test_router_client_has_a_small_token_limit_a_short_timeout_and_no_retry(tmp_path):

    # The same model as the other calls, but a lightweight call the citizen waits for
    env_file = write_env_file(tmp_path / ".env", make_env(LLM_TIMEOUT_SECONDS="30", LLM_MAX_TOKENS="1024"))

    provider = create_intent_router(env_file=env_file).provider

    assert provider.settings.model == make_settings().model
    assert provider.chat_model.max_tokens == INTENT_MAX_TOKENS
    assert provider.chat_model.request_timeout == INTENT_TIMEOUT_SECONDS
    assert provider.chat_model.max_retries == 0
