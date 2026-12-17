"""Tests for app/agents/knowledge_agent/agent.py and rewrite.py with a fake RAG client and a fake
chat model.
"""

import pytest
from helpers import SYNTHETIC_QUESTION, SYNTHETIC_SOURCE, make_env, make_settings
from langchain_core.language_models.fake_chat_models import FakeListChatModel
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage
from pydantic import Field

from app.agents.knowledge_agent.agent import (
    KNOWLEDGE_TEMPERATURE,
    KnowledgeAgent,
    create_knowledge_agent,
    remove_citations,
)
from app.agents.knowledge_agent.prompts import (
    AVAILABLE_DOCUMENTS_SCOPE,
    PROMPT_VERSION,
)
from app.agents.knowledge_agent.rewrite import REWRITE_PROMPT, build_rewrite_messages
from app.agents.knowledge_agent.schemas import KnowledgeSource, ServiceScope
from app.agents.orchestrator.constants import INSUFFICIENT_KNOWLEDGE_REPLY
from app.agents.validation import (
    MAX_QUESTION_LENGTH,
    InvalidQuestionError,
)
from app.context.models import MAX_SEARCH_QUERY_LENGTH, ConversationContext
from app.llm.exceptions import LLMError
from app.llm.provider import LLMProvider
from app.tools.knowledge_rag_client import KnowledgeServiceUnavailableError

# Fakes


class FakeRagClient:
    """Answers like KnowledgeRagClient.retrieve and records each call."""

    def __init__(self, sources=(), error=None):

        self.sources = list(sources)
        self.error = error
        self.calls = []

    def retrieve(
        self,
        question,
        department_id=None,
        service_id=None,
        request_id=None,
        time_left=None,
    ):

        self.calls.append(
            {
                "question": question,
                "department_id": department_id,
                "service_id": service_id,
                "request_id": request_id,
            }
        )
        if self.error is not None:
            raise self.error

        return self.sources


class RecordingChatModel(FakeListChatModel):
    """A fake chat model that counts its calls and keeps the messages of the last one."""

    calls: int = 0
    sent: list = Field(default_factory=list)

    def invoke(self, messages, config=None, **kwargs):

        self.calls += 1
        self.sent = list(messages)

        return super().invoke(messages, config=config, **kwargs)


class FailingFirstChatModel(RecordingChatModel):
    """A fake chat model whose first call times out."""

    def invoke(self, messages, config=None, **kwargs):

        if self.calls == 0:
            self.calls += 1
            raise TimeoutError("synthetic timeout")

        return super().invoke(messages, config=config, **kwargs)


def make_source(number):

    # Synthetic sources with different titles and pages

    source = KnowledgeSource(
        **{
            **SYNTHETIC_SOURCE,
            "chunk_id": f"doc:{number}",
            "document_title": f"Synthetic guide {number}",
            "page_number": number,
        }
    )

    return source


def make_agent(
    sources=(),
    replies=("The answer [1].",),
    rag_error=None,
    scope=AVAILABLE_DOCUMENTS_SCOPE,
    model_class=RecordingChatModel,
):
    """An agent with a fake RAG client and a fake chat model; returns the agent, client, and
    model.
    """

    rag_client = FakeRagClient(sources=sources, error=rag_error)
    chat_model = model_class(responses=list(replies))
    provider = LLMProvider(chat_model=chat_model, settings=make_settings())
    agent = KnowledgeAgent(
        provider=provider, rag_client=rag_client, service_scope=scope
    )

    return agent, rag_client, chat_model


# Answering


def test_answer_uses_the_retrieved_documents():

    agent, _, chat_model = make_agent(
        sources=[make_source(1)], replies=["Hand in form TF-1."]
    )

    answer = agent.answer(SYNTHETIC_QUESTION)

    assert answer.answer == "Hand in form TF-1."
    assert answer.scope == AVAILABLE_DOCUMENTS_SCOPE.scope_id
    assert answer.prompt_version == PROMPT_VERSION
    assert chat_model.calls == 1


def test_no_documents_returns_fixed_reply_without_an_answer_model_call():

    # No evidence means deterministic fallback before generation.

    agent, rag_client, chat_model = make_agent(
        sources=[], replies=["I couldn't find that."]
    )

    answer = agent.answer(SYNTHETIC_QUESTION)

    assert answer.answer == INSUFFICIENT_KNOWLEDGE_REPLY
    assert len(rag_client.calls) == 1
    assert chat_model.calls == 0


def test_short_message_skips_the_search_and_goes_to_the_model():

    # "hi" is too short for the knowledge service, so the model answers it without documents

    agent, rag_client, chat_model = make_agent(
        sources=[make_source(1)], replies=["Hello! How can I help?"]
    )

    answer = agent.answer("hi")

    assert answer.answer == "Hello! How can I help?"
    assert rag_client.calls == []
    assert chat_model.calls == 1


def test_default_scope_searches_every_document():

    agent, rag_client, _ = make_agent(sources=[make_source(1)])

    agent.answer(SYNTHETIC_QUESTION, request_id="abc123")

    assert rag_client.calls == [
        {
            "question": SYNTHETIC_QUESTION,
            "department_id": None,
            "service_id": None,
            "request_id": "abc123",
        }
    ]


def test_a_narrower_scope_filters_the_search():

    scope = ServiceScope(
        scope_id="test_scope",
        description="Synthetic services",
        department_id="TEST",
        service_id="TEST_SERVICE",
    )
    agent, rag_client, _ = make_agent(sources=[make_source(1)], scope=scope)

    answer = agent.answer(SYNTHETIC_QUESTION)

    assert rag_client.calls[0]["department_id"] == "TEST"
    assert rag_client.calls[0]["service_id"] == "TEST_SERVICE"
    assert answer.scope == "test_scope"


def test_question_is_cleaned_before_retrieval():

    agent, rag_client, _ = make_agent(sources=[])

    agent.answer("  What   do I\n hand in?  ")

    assert rag_client.calls[0]["question"] == "What do I hand in?"


@pytest.mark.parametrize("question", ["   ", "x" * 1001])
def test_unsearchable_question_is_rejected_before_retrieval(question):

    # These cannot be answered, so neither the knowledge service nor the model is called

    agent, rag_client, chat_model = make_agent()

    with pytest.raises(InvalidQuestionError):
        agent.answer(question)

    assert rag_client.calls == []
    assert chat_model.calls == 0


def test_retrieval_errors_reach_the_caller():

    # No answer is made without the documents

    agent, _, chat_model = make_agent(
        rag_error=KnowledgeServiceUnavailableError("Knowledge service is not reachable")
    )

    with pytest.raises(KnowledgeServiceUnavailableError):
        agent.answer(SYNTHETIC_QUESTION)

    assert chat_model.calls == 0


# Query rewriting

HISTORY = [
    HumanMessage(content="How do I register for a TIN?"),
    AIMessage(content="Online or in person?"),
]


def test_first_question_is_searched_without_a_rewrite():

    agent, rag_client, chat_model = make_agent(
        sources=[make_source(1)], replies=["Hand in form TF-1."]
    )

    agent.answer(SYNTHETIC_QUESTION)

    assert rag_client.calls[0]["question"] == SYNTHETIC_QUESTION
    assert chat_model.calls == 1


def test_follow_up_is_searched_with_the_rewritten_query():

    agent, rag_client, chat_model = make_agent(
        sources=[make_source(1)],
        replies=[
            "How do I register for a TIN online?",
            "Register on the synthetic portal.",
        ],
    )

    answer = agent.answer("Online", history=HISTORY)

    assert rag_client.calls[0]["question"] == "How do I register for a TIN online?"
    assert answer.answer == "Register on the synthetic portal."
    assert chat_model.calls == 2


def test_rewritten_query_is_one_line_without_quotes():

    agent, rag_client, _ = make_agent(
        replies=['"TIN online\n registration"', "Answer."]
    )

    agent.answer("Online", history=HISTORY)

    assert rag_client.calls[0]["question"] == "TIN online registration"


def test_failed_rewrite_searches_the_citizens_words():

    agent, rag_client, _ = make_agent(
        sources=[make_source(1)], replies=["Answer."], model_class=FailingFirstChatModel
    )

    answer = agent.answer("Online", history=HISTORY)

    assert rag_client.calls[0]["question"] == "Online"
    assert answer.answer == "Answer."


def test_rewrite_prompt_holds_the_chat_and_the_latest_message():

    messages = build_rewrite_messages("Online", HISTORY)

    assert isinstance(messages[0], SystemMessage)
    assert messages[0].content == REWRITE_PROMPT
    assert messages[1].content == (
        "Conversation so far:\n"
        "Citizen: How do I register for a TIN?\n"
        "Assistant: Online or in person?\n\n"
        "Latest message:\nOnline"
    )


# Creating the agent


def test_knowledge_agent_answers_at_a_fixed_low_temperature(tmp_path, monkeypatch):

    # A .env asking for a high temperature, with no real settings in the environment

    env = {
        **make_env(LLM_TEMPERATURE="0.7"),
        "KNOWLEDGE_SERVICE_URL": "http://knowledge.test",
        "KNOWLEDGE_TOP_K": "5",
        "KNOWLEDGE_TIMEOUT_SECONDS": "10",
    }
    for name in env:
        monkeypatch.delenv(name, raising=False)
    env_file = tmp_path / ".env"
    lines = []
    for name, value in env.items():
        lines.append(f"{name}={value}\n")
    env_file.write_text("".join(lines), encoding="utf-8")

    agent = create_knowledge_agent(env_file=env_file)

    assert KNOWLEDGE_TEMPERATURE == 0.1
    assert agent.provider.settings.temperature == 0.1
    assert agent.provider.chat_model.temperature == 0.1


# Search query

PASSPORT_CONTEXT = ConversationContext(active_service="passport renewal")


def test_search_uses_the_rewritten_query_and_the_model_gets_the_question():

    agent, rag_client, chat_model = make_agent(sources=[make_source(1)])

    agent.answer(
        "How much does it cost?",
        context=PASSPORT_CONTEXT,
        search_query="passport renewal fee",
    )

    # Only the search is rewritten; the model answers the citizen's own words

    assert rag_client.calls[0]["question"] == "passport renewal fee"
    assert chat_model.sent[-1].content == "How much does it cost?"


def test_without_a_rewritten_query_the_active_service_is_added_to_the_search():

    agent, rag_client, _ = make_agent(sources=[])

    agent.answer("How much does it cost?", context=PASSPORT_CONTEXT)

    assert rag_client.calls[0]["question"] == "passport renewal: How much does it cost?"


def test_service_already_in_the_question_is_not_added_again():

    agent, rag_client, _ = make_agent(sources=[])

    agent.answer("What is the Passport Renewal fee?", context=PASSPORT_CONTEXT)

    assert rag_client.calls[0]["question"] == "What is the Passport Renewal fee?"


def test_without_context_the_search_uses_the_question():

    agent, rag_client, _ = make_agent(sources=[])

    agent.answer("How much does it cost?")

    assert rag_client.calls[0]["question"] == "How much does it cost?"


def test_rewritten_query_with_personal_details_is_cleaned_before_the_search():

    agent, rag_client, _ = make_agent(sources=[])

    agent.answer(
        "Is my form done?",
        search_query="passport status for synthetic@example.test 0771234567",
    )

    searched = rag_client.calls[0]["question"]
    assert searched == "passport status for"
    assert "0771234567" not in searched
    assert "@" not in searched


def test_rewritten_query_too_short_after_cleaning_falls_back():

    agent, rag_client, _ = make_agent(sources=[])

    agent.answer(
        "How much does it cost?", context=PASSPORT_CONTEXT, search_query="ab 0771234567"
    )

    assert rag_client.calls[0]["question"] == "passport renewal: How much does it cost?"


def test_long_rewritten_query_is_shortened_before_the_search():

    agent, rag_client, _ = make_agent(sources=[])

    agent.answer(
        "How much does it cost?", search_query="x" * (MAX_SEARCH_QUERY_LENGTH + 50)
    )

    assert rag_client.calls[0]["question"] == "x" * MAX_SEARCH_QUERY_LENGTH


def test_service_prefix_that_would_make_the_search_too_long_is_left_out():

    # The knowledge service refuses text over its limit, so the question goes alone

    question = "x" * MAX_QUESTION_LENGTH
    agent, rag_client, _ = make_agent(sources=[])

    agent.answer(question, context=PASSPORT_CONTEXT)

    assert rag_client.calls[0]["question"] == question


def test_short_message_is_not_searched_even_with_a_rewritten_query():

    agent, rag_client, chat_model = make_agent(sources=[], replies=["Hello!"])

    agent.answer("hi", context=PASSPORT_CONTEXT, search_query="passport renewal")

    assert rag_client.calls == []
    assert chat_model.calls == 1


# Removing document numbers


def test_model_document_numbers_are_removed():

    agent, _, _ = make_agent(
        sources=[make_source(1), make_source(3)],
        replies=["First [3], then [1]. Also [1, 3]."],
    )

    answer = agent.answer(SYNTHETIC_QUESTION)

    assert answer.answer == "First, then. Also."


def test_answer_of_only_document_numbers_is_an_llm_error():

    # Nothing would be left to show the citizen

    agent, _, _ = make_agent(sources=[make_source(1)], replies=["[1]"])

    with pytest.raises(LLMError):
        agent.answer(SYNTHETIC_QUESTION)


@pytest.mark.parametrize(
    "text, expected",
    [
        ("Hand in form TF-1 [1].", "Hand in form TF-1."),
        ("See [1][2] and [10].", "See and."),
        ("Fees are listed [1, 2].", "Fees are listed."),
        ("No numbers here.", "No numbers here."),
        ("Bring [your NIC] and the form.", "Bring [your NIC] and the form."),
    ],
)
def test_remove_citations(text, expected):

    assert remove_citations(text) == expected
