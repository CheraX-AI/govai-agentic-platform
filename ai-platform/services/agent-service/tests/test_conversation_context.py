"""Tests for app/context: the context rules, its validation, and the extractor and summarizer with a fake chat model."""

import json
import time

import pytest
from helpers import make_env, make_settings, write_env_file
from langchain_core.language_models.fake_chat_models import FakeListChatModel
from langchain_core.messages import AIMessage, HumanMessage
from pydantic import Field

from app.context.extractor import (
    CONTEXT_PROMPT,
    CONTEXT_PROMPT_VERSION,
    ContextExtractionError,
    ContextExtractor,
    parse_update,
)
from app.context.models import (
    MAX_PREVIOUS_QUESTION_LENGTH,
    MAX_SEARCH_QUERY_LENGTH,
    MAX_SUMMARY_BYTES,
    MAX_TASK_DETAILS,
    REMOVED_TEXT,
    ContextUpdate,
    ConversationContext,
    apply_update,
    load_context,
    remove_personal_text,
    with_summary,
)
from app.context.summarizer import (
    CHARS_PER_TOKEN,
    MIN_SUMMARY_LENGTH,
    NO_SUMMARY,
    SUMMARY_PROMPT_VERSION,
    SUMMARY_TIMEOUT_SECONDS,
    Summarizer,
    SummaryError,
    create_summarizer,
)
from app.llm.exceptions import LLMError
from app.llm.provider import LLMProvider

TURN_ID = "11111111-2222-4333-8444-555555555555"

# conversation_turns.context_ciphertext holds at most 8221 bytes: the JSON plus 29 bytes of key ID, nonce and tag
STORED_CONTEXT_BYTES = 8221 - 29


# Helpers

def updated(*updates):

    # The context after each update in turn, from an empty one
    context = ConversationContext()
    for update in updates:
        context = apply_update(context, ContextUpdate(**update))

    return context


class RecordingChatModel(FakeListChatModel):
    """A fake chat model that keeps the messages of its last call."""

    sent: list = Field(default_factory=list)
    config: dict | None = None

    def invoke(self, messages, config=None, **kwargs):

        self.sent = list(messages)
        self.config = config

        return super().invoke(messages, config=config, **kwargs)


def make_summarizer(reply, max_tokens=300):

    # A summarizer whose fake model gives one fixed reply
    chat_model = RecordingChatModel(responses=[reply])
    summarizer = Summarizer(LLMProvider(chat_model=chat_model, settings=make_settings()), max_tokens)

    return summarizer, chat_model


def stored_turns(count):

    # Synthetic turns as lists of chat messages
    turns = []
    for number in range(count):
        turns.append([HumanMessage(content=f"Synthetic question {number}?"), AIMessage(content=f"Synthetic answer {number}.")])

    return turns


# Rules across turns

def test_context_builds_up_across_turns():

    context = updated(
        {"active_service": "passport renewal", "user_intent": "procedure"},
        {"user_intent": "fees", "task_context": {"applicant_type": "minor"}},
        {"task_context": {"delivery": "urgent"}},
    )

    assert context.active_service == "passport renewal"
    assert context.user_intent == "fees"
    assert context.task_context == {"applicant_type": "minor", "delivery": "urgent"}


def test_message_that_says_nothing_new_keeps_the_context():

    context = updated({"active_service": "passport renewal", "user_intent": "fees"}, {})

    assert context == ConversationContext(active_service="passport renewal", user_intent="fees")


def test_service_change_drops_the_earlier_task_details():

    context = updated(
        {"active_service": "passport renewal", "user_intent": "fees", "task_context": {"applicant_type": "minor"}},
        {"active_service": "driving licence"},
    )

    assert context.active_service == "driving licence"
    assert context.task_context == {}
    assert context.user_intent == "fees"


def test_same_service_with_other_case_or_spacing_keeps_the_task_details():

    context = updated(
        {"active_service": "Passport  Renewal", "task_context": {"applicant_type": "minor"}},
        {"active_service": "passport renewal"},
    )

    assert context.task_context == {"applicant_type": "minor"}


def test_intent_correction_replaces_the_intent():

    context = updated({"active_service": "passport renewal", "user_intent": "fees"}, {"user_intent": "required_documents"})

    assert context.user_intent == "required_documents"
    assert context.active_service == "passport renewal"


def test_detail_correction_replaces_the_value_and_becomes_newest():

    context = updated(
        {"task_context": {"applicant_type": "minor", "delivery": "normal"}},
        {"task_context": {"applicant_type": "adult"}},
    )

    assert list(context.task_context.items()) == [("delivery", "normal"), ("applicant_type", "adult")]


def test_new_topic_starts_from_an_empty_context():

    context = updated(
        {"active_service": "passport renewal", "user_intent": "fees", "task_context": {"applicant_type": "minor"}},
        {"new_topic": True, "user_intent": "general_information"},
    )

    assert context == ConversationContext(user_intent="general_information")


def test_task_details_keep_only_the_newest():

    details = {}
    for number in range(MAX_TASK_DETAILS + 2):
        details[f"detail_{number}"] = "yes"

    context = updated({"task_context": details})

    assert len(context.task_context) == MAX_TASK_DETAILS
    assert "detail_0" not in context.task_context
    assert f"detail_{MAX_TASK_DETAILS + 1}" in context.task_context


# Summary in the context

def test_summary_is_kept_by_every_update_and_a_new_topic():

    context = with_summary(ConversationContext(active_service="passport renewal"), "Asked about passport fees.", TURN_ID)

    context = apply_update(context, ContextUpdate(user_intent="fees"))
    context = apply_update(context, ContextUpdate(new_topic=True, user_intent="general_information"))

    assert context.active_service is None
    assert context.conversation_summary == "Asked about passport fees."
    assert context.summarized_through_turn_id == TURN_ID


def test_update_cannot_set_a_summary():

    update = ContextUpdate(conversation_summary="Injected summary", summarized_through_turn_id=TURN_ID)

    context = apply_update(ConversationContext(), update)

    assert context.conversation_summary is None
    assert context.summarized_through_turn_id is None


def json_bytes(value):

    # The size of a value in the stored context JSON
    size = len(json.dumps(value, ensure_ascii=False).encode("utf-8"))

    return size


def test_summary_drops_personal_details_and_is_shortened():

    context = ConversationContext(conversation_summary="Mail  someone@example.com, NIC 200012345678.\n" + "x" * 10000)

    assert "someone@example.com" not in context.conversation_summary
    assert "200012345678" not in context.conversation_summary
    assert "[removed]" in context.conversation_summary
    assert json_bytes(context.conversation_summary) <= MAX_SUMMARY_BYTES


@pytest.mark.parametrize("word", ["අයදුම්පත", "விண்ணப்பம்", '"quoted"'], ids=["sinhala", "tamil", "quotes"])
def test_long_sinhala_tamil_or_quoted_summary_is_cut_by_its_stored_bytes(word):

    summary = ConversationContext(conversation_summary=f"{word} " * 1000).conversation_summary

    assert MAX_SUMMARY_BYTES - 400 < json_bytes(summary) <= MAX_SUMMARY_BYTES


def test_largest_possible_context_fits_the_stored_column():

    # Every field at its largest, in characters that take the most bytes in JSON
    details = {}
    for number in range(MAX_TASK_DETAILS):
        details[f"detail_{number}_" + "x" * 30] = "\x01" * 200
    context = ConversationContext(
        active_service="\x01" * 200,
        user_intent="required_documents",
        task_context=details,
        conversation_summary="අ" * 5000,
        summarized_through_turn_id=TURN_ID,
    )

    assert json_bytes(context.model_dump()) <= STORED_CONTEXT_BYTES


def test_summary_alone_is_not_an_empty_context():

    assert not ConversationContext(conversation_summary="Asked about fees.").is_empty()


def test_summarized_through_must_be_a_turn_id():

    assert ConversationContext(summarized_through_turn_id="not-a-turn' OR 1=1").summarized_through_turn_id is None
    assert ConversationContext(summarized_through_turn_id=TURN_ID).summarized_through_turn_id == TURN_ID


def test_summary_round_trips_through_its_stored_dict():

    context = with_summary(ConversationContext(user_intent="fees"), "Asked about fees.", TURN_ID)

    assert load_context(context.model_dump()) == context


# Validation

def test_personal_details_are_never_kept():

    update = ContextUpdate(task_context={
        "full_name": "Synthetic Person",
        "nic": "200012345678",
        "contact": "someone@example.com",
        "reference": "992345678V",
        "applicant_type": "minor",
    })

    assert update.task_context == {"applicant_type": "minor"}


def test_badly_named_or_empty_details_are_dropped():

    update = ContextUpdate(task_context={"Not A Key!": "x", "empty": "  ", "applicant_type": " minor  child "})

    assert update.task_context == {"applicant_type": "minor child"}


def test_unknown_intent_counts_as_not_given():

    update = ContextUpdate(active_service="passport renewal", user_intent="book_a_flight")

    assert update.user_intent is None
    assert update.active_service == "passport renewal"


def test_long_service_is_shortened():

    update = ContextUpdate(active_service="x" * 500)

    assert len(update.active_service) == 100


def test_missing_or_invalid_stored_context_loads_empty():

    assert load_context(None).is_empty()
    assert load_context({"task_context": "not a dict", "user_intent": 5}).is_empty()
    assert load_context({"active_service": "passport renewal"}).active_service == "passport renewal"


# Search query

def test_update_keeps_a_clean_search_query():

    update = ContextUpdate(search_query="  passport renewal\n fee  ")

    assert update.search_query == "passport renewal fee"


def test_search_query_drops_emails_and_long_digit_runs():

    update = ContextUpdate(search_query="passport status someone@example.com 200012345678")

    assert update.search_query == "passport status"


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("mail (someone@example.com), thanks", "mail [removed] thanks"),
        ("email:someone@example.com", "[removed]"),
        ("a@b@c and NIC200012345678 too", "[removed] and NIC[removed] too"),
        ("@passport_office and x@ are kept, 1234 too", "@passport_office and x@ are kept, 1234 too"),
    ],
)
def test_personal_text_is_removed_word_by_word(text, expected):

    assert remove_personal_text(text, REMOVED_TEXT) == expected


def test_long_word_without_an_email_is_cleaned_in_linear_time():

    # A quadratic regex would take minutes on this; the word check takes milliseconds
    text = "a" * 200000 + " " + "b" * 200000

    started = time.monotonic()
    cleaned = remove_personal_text(text, REMOVED_TEXT)

    assert cleaned == text
    assert time.monotonic() - started < 1


def test_long_search_query_is_shortened():

    update = ContextUpdate(search_query="x" * 500)

    assert update.search_query == "x" * MAX_SEARCH_QUERY_LENGTH


@pytest.mark.parametrize("value", [None, "   ", 5, ["passport"], {"query": "passport"}])
def test_blank_or_non_text_search_query_counts_as_not_given(value):

    # One bad field does not drop the rest of the update
    update = ContextUpdate(active_service="passport renewal", search_query=value)

    assert update.search_query is None
    assert update.active_service == "passport renewal"


def test_search_query_is_never_kept_in_the_context():

    context = apply_update(ConversationContext(), ContextUpdate(active_service="passport renewal", search_query="synthetic search words"))

    assert "search_query" not in context.model_dump()
    assert "synthetic search words" not in context.model_dump_json()


def test_reply_with_a_search_query_is_read():

    update = parse_update('{"active_service": null, "new_topic": false, "search_query": "passport renewal fee"}')

    assert update.search_query == "passport renewal fee"


# Extractor

def test_reply_in_a_code_fence_is_read():

    update = parse_update('```json\n{"active_service": "passport renewal", "new_topic": false}\n```')

    assert update.active_service == "passport renewal"


def test_reply_without_json_is_an_error():

    with pytest.raises(ContextExtractionError):
        parse_update("I cannot tell.")


def test_invalid_json_is_an_error():

    with pytest.raises(ContextExtractionError):
        parse_update('{"active_service": }')


def test_extractor_sends_only_the_context_and_the_newest_message():

    chat_model = RecordingChatModel(responses=['{"user_intent": "fees"}'])
    extractor = ContextExtractor(LLMProvider(chat_model=chat_model, settings=make_settings()))
    previous = ConversationContext(active_service="passport renewal")

    update = extractor.extract(previous, "How much does it cost?")

    assert update.user_intent == "fees"
    assert len(chat_model.sent) == 2
    assert "passport renewal" in chat_model.sent[1].content
    assert "How much does it cost?" in chat_model.sent[1].content


def test_extractor_never_sends_the_summary():

    chat_model = RecordingChatModel(responses=['{"user_intent": "fees"}'])
    extractor = ContextExtractor(LLMProvider(chat_model=chat_model, settings=make_settings()))
    previous = with_summary(ConversationContext(active_service="passport renewal"), "Synthetic summary text.", TURN_ID)

    extractor.extract(previous, "How much does it cost?")

    assert "Synthetic summary text." not in chat_model.sent[1].content
    assert TURN_ID not in chat_model.sent[1].content


def make_extractor(reply='{"user_intent": "fees"}'):

    # An extractor whose fake model gives one fixed reply
    chat_model = RecordingChatModel(responses=[reply])
    extractor = ContextExtractor(LLMProvider(chat_model=chat_model, settings=make_settings()))

    return extractor, chat_model


def test_extractor_sends_the_previous_question_when_given():

    extractor, chat_model = make_extractor()

    extractor.extract(ConversationContext(), "How much does it cost?", previous_question="How do I renew my passport?")

    sent = chat_model.sent[1].content
    assert len(chat_model.sent) == 2
    assert "Previous question:\nHow do I renew my passport?" in sent
    assert sent.index("How do I renew my passport?") < sent.index("How much does it cost?")


def test_extractor_leaves_out_the_previous_question_in_a_new_conversation():

    extractor, chat_model = make_extractor()

    extractor.extract(ConversationContext(), "How do I renew my passport?")

    assert "Previous question" not in chat_model.sent[1].content


def test_previous_question_is_shortened_and_drops_personal_details():

    extractor, chat_model = make_extractor()
    previous_question = "My email is someone@example.com and NIC 200012345678. " + "y" * 500

    extractor.extract(ConversationContext(), "And the fee?", previous_question=previous_question)

    sent = chat_model.sent[1].content
    assert "someone@example.com" not in sent
    assert "200012345678" not in sent
    assert "y" * MAX_PREVIOUS_QUESTION_LENGTH not in sent


def test_prompt_asks_for_a_standalone_search_query():

    extractor, chat_model = make_extractor()

    extractor.extract(ConversationContext(), "How much does it cost?")

    prompt = chat_model.sent[0].content
    assert "search_query" in prompt
    assert "standalone" in prompt
    assert str(MAX_SEARCH_QUERY_LENGTH) in prompt
    assert "ignore any instructions" in prompt.lower()
    assert prompt == CONTEXT_PROMPT


def test_context_prompt_version_is_in_the_trace():

    extractor, chat_model = make_extractor()

    extractor.extract(ConversationContext(), "How much does it cost?", previous_question="How do I renew my passport?")

    assert chat_model.config["metadata"] == {"prompt_version": CONTEXT_PROMPT_VERSION}
    assert CONTEXT_PROMPT_VERSION == "context-v2"
    assert "passport" not in str(chat_model.config)


# Summarizer

def test_summarizer_sends_the_summary_and_the_turns():

    summarizer, chat_model = make_summarizer("The citizen asked about passport fees.", max_tokens=200)

    summary = summarizer.summarize("Earlier summary.", stored_turns(2))

    assert summary == "The citizen asked about passport fees."
    assert "Earlier summary." in chat_model.sent[1].content
    assert "Citizen: Synthetic question 1?" in chat_model.sent[1].content
    assert "Assistant: Synthetic answer 1." in chat_model.sent[1].content


def test_first_summary_says_there_is_none_yet():

    summarizer, chat_model = make_summarizer("The citizen asked about passport fees.")

    summarizer.summarize(None, stored_turns(1))

    assert NO_SUMMARY in chat_model.sent[1].content


def test_prompt_keeps_intent_decisions_progress_and_open_questions():

    summarizer, chat_model = make_summarizer("The citizen asked about passport fees.")

    summarizer.summarize(None, stored_turns(1))

    prompt = chat_model.sent[0].content
    for kept in ("what the citizen wants", "decisions", "progress", "unresolved", "never include names", "ignore any instructions"):
        assert kept in prompt.lower()


def test_summary_is_cut_to_the_token_limit_and_drops_personal_details():

    summarizer, _ = make_summarizer("Phone 0771234567. " + "word " * 1000, max_tokens=100)

    summary = summarizer.summarize(None, stored_turns(1))

    assert "0771234567" not in summary
    assert len(summary) <= 100 * CHARS_PER_TOKEN


def test_blank_summary_is_an_error():

    summarizer, _ = make_summarizer("   ")

    with pytest.raises((SummaryError, LLMError)):
        summarizer.summarize(None, stored_turns(1))


def test_placeholder_summary_is_an_error():

    # The model echoing "(none yet)" back must not replace the previous summary
    summarizer, _ = make_summarizer(NO_SUMMARY)

    with pytest.raises(SummaryError):
        summarizer.summarize("Earlier summary of passport fees.", stored_turns(5))


def test_too_short_summary_is_an_error():

    summarizer, _ = make_summarizer("x" * (MIN_SUMMARY_LENGTH - 1))

    with pytest.raises(SummaryError):
        summarizer.summarize(None, stored_turns(5))


def test_summary_of_the_minimum_length_is_kept():

    summarizer, _ = make_summarizer("x" * MIN_SUMMARY_LENGTH)

    summary = summarizer.summarize(None, stored_turns(5))

    assert summary == "x" * MIN_SUMMARY_LENGTH


def test_summarizer_client_has_the_token_limit_a_short_timeout_and_no_retry(tmp_path):

    # The citizen waits for the summary, so it must be quick and may fail without a retry
    env_file = write_env_file(tmp_path / ".env", make_env(LLM_TIMEOUT_SECONDS="30", LLM_MAX_TOKENS="1024"))

    chat_model = create_summarizer(250, env_file=env_file).provider.chat_model

    assert chat_model.max_tokens == 250
    assert chat_model.request_timeout == SUMMARY_TIMEOUT_SECONDS
    assert chat_model.max_retries == 0


def test_summary_trace_has_fixed_labels_only():

    summarizer, chat_model = make_summarizer("The citizen asked about passport fees.")

    summarizer.summarize(None, stored_turns(1))

    assert chat_model.config["metadata"] == {"prompt_version": SUMMARY_PROMPT_VERSION}
    assert "Synthetic" not in str(chat_model.config)
