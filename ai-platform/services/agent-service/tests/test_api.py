"""Tests for app/api: the chat API that core-service calls, with fake graphs and a fake
conversation store.

Only synthetic questions and answers are used.
"""

import logging

import pytest
from fake_checkpointer import FakeCheckpointer, make_serializer
from fake_conversations import FakeConversationStore
from fastapi.testclient import TestClient
from langchain_core.messages import AIMessage

from app.agents.knowledge_agent.schemas import KnowledgeAnswer
from app.agents.orchestrator.constants import (
    FAILURE_INVALID_QUESTION,
    FAILURE_UNAVAILABLE,
)
from app.agents.orchestrator.workflow import build_graph
from app.agents.validation import (
    LONG_QUESTION_REPLY,
    InvalidQuestionError,
)
from app.api.config import AgentAPIConfigError, AgentAPISettings, load_api_settings
from app.api.conversations import CONVERSATIONS_PATH
from app.api.main import CHAT_PATH, INVALID_REQUEST_DETAIL, create_app
from app.context.models import ContextUpdate
from app.conversations.service import ConversationService
from app.intent.models import INTENT_CHAT, INTENT_SERVICE_REQUEST, IntentDecision
from app.llm.exceptions import LLMTimeoutError
from app.memory.window import SUMMARY_PENDING_TURNS

TEST_TOKEN = "synthetic-service-token-0123456789abcdef"
CITIZEN = "11111111-2222-4333-8444-555555555555"
OTHER_CITIZEN = "66666666-7777-4888-9999-000000000000"
AUTH = {"Authorization": f"Bearer {TEST_TOKEN}", "X-GovAI-Citizen": CITIZEN}
QUESTION = "What do I hand in at the test passport counter?"
CONVERSATION_ID = "3f2b8c1e-9a4d-4f6b-8c2e-1d7a5b9e0f34"


# Fakes


class FakeGraph:
    """Returns a fixed graph result, or raises, and records each run."""

    def __init__(self, result=None, error=None):

        self.result = result
        self.error = error
        self.calls = []

    def invoke(self, state, config=None, **kwargs):

        self.calls.append({"state": state, "config": config, **kwargs})
        if self.error is not None:
            raise self.error

        return self.result


class FakeKnowledgeAgent:
    """Answers like KnowledgeAgent.answer, or raises the given error."""

    def __init__(self, answer=None, error=None):

        self.answer_value = answer
        self.error = error

    def answer(
        self,
        question,
        request_id=None,
        history=(),
        context=None,
        deadline=None,
        search_query=None,
    ):

        if self.error is not None:
            raise self.error

        return self.answer_value


def answered(answer="Hand in form TF-1."):

    # A successful graph result with the given answer

    result = {
        "messages": [AIMessage(content=answer)],
        "reply": AIMessage(content=answer),
        "knowledge_answer": {
            "answer": answer,
            "scope": "govai_documents",
            "prompt_version": "v2",
        },
        "failure": None,
    }

    return result


def make_client(graph, auth_mode="bearer", host="127.0.0.1"):

    # Settings built directly, without reading .env; host is the caller's address

    token = TEST_TOKEN if auth_mode == "bearer" else None
    settings = AgentAPISettings(auth_mode=auth_mode, token=token)
    client = TestClient(
        create_app(graph=graph, settings=settings), client=(host, 50000)
    )

    return client


def post(client, body=None, headers=AUTH, **kwargs):

    with client:
        response = client.post(
            CHAT_PATH,
            json={"message": QUESTION} if body is None else body,
            headers=headers,
            **kwargs,
        )

    return response


# Success


def test_answer_matches_the_core_service_contract():

    response = post(make_client(FakeGraph(answered())))

    # Only the answer: the citizen is not shown which documents it came from

    assert response.status_code == 200
    assert response.json() == {"answer": "Hand in form TF-1."}


def test_only_the_question_reaches_the_graph():

    graph = FakeGraph(answered())

    post(make_client(graph), headers={**AUTH, "X-Request-ID": "abc123"})

    messages = graph.calls[0]["state"]["messages"]
    assert len(messages) == 1
    assert messages[0].content == QUESTION
    assert graph.calls[0]["config"]["metadata"]["request_id"] == "abc123"


# Memory off


def test_without_memory_no_conversation_id_is_returned():

    graph = FakeGraph(answered())

    response = post(make_client(graph), body={"message": QUESTION})

    # Nothing is stored, so there is no conversation to name; the run gets only its deadline

    assert response.status_code == 200
    assert response.json() == {"answer": "Hand in form TF-1."}
    assert graph.calls[0]["state"] == {"messages": graph.calls[0]["state"]["messages"]}
    assert len(graph.calls[0]["state"]["messages"]) == 1
    assert list(graph.calls[0]["config"]["configurable"]) == ["deadline"]


def test_without_memory_a_conversation_id_is_not_found():

    graph = FakeGraph(answered())

    response = post(
        make_client(graph),
        body={"message": QUESTION, "conversation_id": CONVERSATION_ID},
    )

    # A 404 makes the app drop the ID and start a new chat, instead of failing every follow-up

    assert response.status_code == 404
    assert graph.calls == []


@pytest.mark.parametrize(
    "conversation_id",
    [
        "",
        CONVERSATION_ID.upper(),
        CONVERSATION_ID.replace("-", ""),
        "{" + CONVERSATION_ID + "}",
        " " + CONVERSATION_ID,
        "00000000-0000-0000-0000-000000000000",
        "3f2b8c1e-9a4d-0f6b-8c2e-1d7a5b9e0f34",
        "3f2b8c1e-9a4d-4f6b-0c2e-1d7a5b9e0f34",
        123,
    ],
)
def test_malformed_conversation_id_is_422(conversation_id):

    graph = FakeGraph(answered())

    response = post(
        make_client(graph),
        body={"message": QUESTION, "conversation_id": conversation_id},
    )

    assert response.status_code == 422
    assert response.json() == {"detail": INVALID_REQUEST_DETAIL}
    assert graph.calls == []


def test_request_id_is_returned_and_unsafe_ids_are_replaced():

    response = post(
        make_client(FakeGraph(answered())),
        headers={**AUTH, "X-Request-ID": "bad id\x01"},
    )

    assert response.headers["X-Request-ID"] != "bad id\x01"
    assert len(response.headers["X-Request-ID"]) == 32


def test_no_documents_found_is_an_answer():

    response = post(
        make_client(FakeGraph(answered(answer="I could not find this information.")))
    )

    assert response.status_code == 200
    assert response.json() == {"answer": "I could not find this information."}


def test_invalid_question_returns_the_advice_as_the_answer():

    result = {
        "messages": [AIMessage(content=LONG_QUESTION_REPLY)],
        "reply": AIMessage(content=LONG_QUESTION_REPLY),
        "knowledge_answer": None,
        "failure": FAILURE_INVALID_QUESTION,
    }

    response = post(make_client(FakeGraph(result)))

    assert response.status_code == 200
    assert response.json() == {"answer": LONG_QUESTION_REPLY}


def test_real_graph_with_a_fake_agent():

    answer = KnowledgeAnswer(
        answer="Hand in form TF-1.", scope="govai_documents", prompt_version="v2"
    )

    response = post(make_client(build_graph(FakeKnowledgeAgent(answer=answer))))

    assert response.status_code == 200
    assert response.json() == {"answer": "Hand in form TF-1."}


def test_real_graph_invalid_question_is_not_an_outage():

    graph = build_graph(
        FakeKnowledgeAgent(error=InvalidQuestionError(LONG_QUESTION_REPLY))
    )

    response = post(make_client(graph))

    assert response.status_code == 200
    assert response.json()["answer"] == LONG_QUESTION_REPLY


# Failures


def test_rag_or_llm_failure_is_503_not_an_answer():

    graph = build_graph(
        FakeKnowledgeAgent(error=LLMTimeoutError("The LLM provider did not respond"))
    )

    response = post(make_client(graph))

    assert response.status_code == 503
    assert "LLM provider" not in response.text


def test_unexpected_graph_error_is_503_without_details():

    response = post(
        make_client(FakeGraph(error=RuntimeError("secret internal detail")))
    )

    assert response.status_code == 503
    assert "secret" not in response.text


def test_empty_answer_is_503():

    response = post(make_client(FakeGraph(answered(answer=""))))

    assert response.status_code == 503


def test_unavailable_failure_flag_is_503():

    result = {
        "messages": [AIMessage(content="down")],
        "reply": AIMessage(content="down"),
        "knowledge_answer": None,
        "failure": FAILURE_UNAVAILABLE,
    }

    response = post(make_client(FakeGraph(result)))

    assert response.status_code == 503


# Authentication


@pytest.mark.parametrize(
    "headers",
    [
        {},
        {"Authorization": "Bearer wrong-token"},
        {"Authorization": f"Basic {TEST_TOKEN}"},
        {"Authorization": TEST_TOKEN},
        {"Authorization": f"Bearer {TEST_TOKEN}x"},
    ],
)
def test_wrong_or_missing_token_is_401_and_the_graph_is_not_run(headers):

    graph = FakeGraph(answered())

    response = post(make_client(graph), headers=headers)

    assert response.status_code == 401
    assert graph.calls == []


def test_token_is_checked_before_the_body():

    # An attacker without the token learns nothing about the body rules

    response = post(make_client(FakeGraph(answered())), body={"wrong": 1}, headers={})

    assert response.status_code == 401


@pytest.mark.parametrize(
    "citizen",
    [None, "", "has space", "x" * 256],
)
def test_missing_or_invalid_citizen_is_401_and_the_graph_is_not_run(citizen):

    graph = FakeGraph(answered())
    headers = {"Authorization": f"Bearer {TEST_TOKEN}"}
    if citizen is not None:
        headers["X-GovAI-Citizen"] = citizen

    response = post(make_client(graph), headers=headers)

    assert response.status_code == 401
    assert graph.calls == []


def test_citizen_is_never_trusted_without_the_service_token():

    graph = FakeGraph(answered())

    response = post(make_client(graph), headers={"X-GovAI-Citizen": CITIZEN})

    assert response.status_code == 401
    assert graph.calls == []


def test_auth_mode_none_needs_no_token_but_still_a_citizen():

    client = make_client(FakeGraph(answered()), auth_mode="none")

    assert post(client, headers={"X-GovAI-Citizen": CITIZEN}).status_code == 200
    assert post(client, headers={}).status_code == 401


@pytest.mark.parametrize("host", ["172.18.0.5", "10.0.0.2", "testclient"])
def test_auth_mode_none_refuses_a_caller_from_another_machine(host):

    graph = FakeGraph(answered())
    client = make_client(graph, auth_mode="none", host=host)

    assert post(client, headers={"X-GovAI-Citizen": CITIZEN}).status_code == 401
    assert graph.calls == []


# Request validation


@pytest.mark.parametrize(
    "body",
    [
        {},
        {"message": ""},
        {"message": 123},
        {"message": "x" * 4001},
        {"message": QUESTION, "user_id": "someone"},
        [QUESTION],
    ],
)
def test_invalid_body_is_422_without_echoing_it(body):

    graph = FakeGraph(answered())

    response = post(make_client(graph), body=body)

    assert response.status_code == 422
    assert response.json() == {"detail": INVALID_REQUEST_DETAIL}
    assert graph.calls == []


def test_question_and_answer_are_not_logged(caplog):

    with caplog.at_level(logging.DEBUG):
        post(
            make_client(FakeGraph(answered(answer="Synthetic secret answer"))),
            body={"message": "Synthetic secret question"},
        )
        post(
            make_client(FakeGraph(answered())),
            body={"message": "Synthetic secret question", "extra": 1},
        )

    assert "Synthetic secret" not in caplog.text


def test_health_needs_no_token():

    with make_client(FakeGraph(answered())) as client:
        response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


# Memory


class RecordingKnowledgeAgent:
    """Answers every question (or raises the queued errors in turn) and records the history it was
    given.
    """

    def __init__(self, errors=()):

        self.errors = list(errors)
        self.histories = []
        self.contexts = []

    def answer(
        self,
        question,
        request_id=None,
        history=(),
        context=None,
        deadline=None,
        search_query=None,
    ):

        self.histories.append([message.content for message in history])
        self.contexts.append(context)
        error = self.errors.pop(0) if self.errors else None
        if error is not None:
            raise error

        answer = KnowledgeAnswer(
            answer=f"Answer to: {question}",
            scope="govai_documents",
            prompt_version="v2",
        )

        return answer


class MemorySetup:
    """The API with the real graph and conversation service, the fake store and the in-memory
    checkpointer.

    Pass the store and checkpointer of another setup to act as a second worker or a restarted
    API.
    """

    def __init__(
        self,
        agent=None,
        max_turns=6,
        store=None,
        checkpointer=None,
        context_extractor=None,
        summarizer=None,
        intent_router=None,
    ):

        self.agent = agent if agent is not None else RecordingKnowledgeAgent()
        self.store = store if store is not None else FakeConversationStore()
        self.checkpointer = (
            checkpointer if checkpointer is not None else FakeCheckpointer()
        )

        # With a summarizer, memory and restores keep the turns that wait for their summary, as in
        # main.py

        pending_turns = SUMMARY_PENDING_TURNS if summarizer is not None else 0
        self.conversations = ConversationService(
            self.store, self.checkpointer, max_turns, 90, 600, pending_turns
        )

        # The summary reads its turns from the store through the service, as in main.py

        memory_graph = build_graph(
            self.agent,
            self.checkpointer,
            max_turns,
            context_extractor,
            summarizer,
            turn_source=self.conversations,
            intent_router=intent_router,
        )
        settings = AgentAPISettings(auth_mode="bearer", token=TEST_TOKEN)
        self.app = create_app(
            graph=build_graph(self.agent, intent_router=intent_router),
            settings=settings,
            memory_graph=memory_graph,
            conversations=self.conversations,
        )
        self.client = TestClient(self.app)

    def listed(self, citizen=CITIZEN):

        # The conversation IDs the citizen's history list shows

        response = self.client.get(
            CONVERSATIONS_PATH, headers={**AUTH, "X-GovAI-Citizen": citizen}
        )
        ids = []
        for conversation in response.json()["conversations"]:
            ids.append(conversation["id"])

        return ids

    def ask(self, question=QUESTION, conversation_id=None, citizen=CITIZEN):

        body = {"message": question}
        if conversation_id is not None:
            body["conversation_id"] = conversation_id

        response = self.client.post(
            CHAT_PATH, json=body, headers={**AUTH, "X-GovAI-Citizen": citizen}
        )

        return response


@pytest.fixture
def setup():

    created = MemorySetup()
    with created.client:
        yield created


def test_first_message_creates_a_conversation_and_returns_its_id(setup):

    response = setup.ask("First question?")

    conversation_id = response.json()["conversation_id"]
    assert response.status_code == 200
    assert response.json()["answer"] == "Answer to: First question?"
    assert setup.store.owns(CITIZEN, conversation_id)
    assert setup.store.statuses(conversation_id) == ["completed"]


def test_greeting_goes_to_the_knowledge_agent_and_starts_a_conversation(setup):

    response = setup.ask("Hi")

    conversation_id = response.json()["conversation_id"]
    assert response.status_code == 200
    assert response.json()["answer"] == "Answer to: Hi"
    assert len(setup.agent.histories) == 1
    assert setup.store.statuses(conversation_id) == ["completed"]
    assert setup.listed() == [conversation_id]


def test_thanks_after_an_answer_goes_to_the_knowledge_agent_with_history(setup):

    conversation_id = setup.ask("First question?").json()["conversation_id"]

    response = setup.ask("Thank you!", conversation_id)

    assert response.json()["answer"] == "Answer to: Thank you!"
    assert len(setup.agent.histories) == 2


class GreetingIntentRouter:
    """Answers "Hello!" as chat; every other message is a service request."""

    def decide(
        self,
        question,
        context=None,
        previous_question=None,
        previous_reply=None,
        timeout=None,
    ):

        if question == "Hello!":
            return IntentDecision(
                intent=INTENT_CHAT, reply="Hello! How can I help you today?"
            )

        return IntentDecision(intent=INTENT_SERVICE_REQUEST)


def test_chat_is_answered_by_the_intent_node_and_saved_like_any_turn(caplog):

    caplog.set_level(logging.INFO)
    chat = MemorySetup(intent_router=GreetingIntentRouter())
    with chat.client:
        response = chat.ask("Hello!")
        conversation_id = response.json()["conversation_id"]
        chat.ask("First question?", conversation_id)

    finished = [
        record
        for record in caplog.records
        if record.getMessage() == "chat request finished"
    ]
    assert response.status_code == 200
    assert response.json()["answer"] == "Hello! How can I help you today?"
    assert chat.store.statuses(conversation_id) == ["completed", "completed"]
    assert chat.agent.histories == [["Hello!", "Hello! How can I help you today?"]]
    assert [record.intent for record in finished] == [
        INTENT_CHAT,
        INTENT_SERVICE_REQUEST,
    ]


def test_failed_first_question_leaves_no_ghost_conversation():

    failing = MemorySetup(
        agent=RecordingKnowledgeAgent(errors=[LLMTimeoutError("down")])
    )
    with failing.client:
        response = failing.ask("First question?")
        listed = failing.listed()

    assert response.status_code == 503
    assert listed == []


def test_invalid_first_question_is_hidden_until_one_is_answered():

    invalid = MemorySetup(
        agent=RecordingKnowledgeAgent(
            errors=[InvalidQuestionError(LONG_QUESTION_REPLY)]
        )
    )
    with invalid.client:
        conversation_id = invalid.ask("Too long?").json()["conversation_id"]
        hidden = invalid.listed()
        invalid.ask("A shorter question?", conversation_id)
        shown = invalid.listed()

    assert hidden == []
    assert shown == [conversation_id]


def test_follow_up_sees_the_earlier_turn_from_the_checkpoint(setup):

    conversation_id = setup.ask("First question?").json()["conversation_id"]
    setup.store.errors["recent_turns"] = AssertionError(
        "the turns must not be read while the checkpoint is current"
    )

    response = setup.ask("What about it?", conversation_id)

    assert response.json() == {
        "answer": "Answer to: What about it?",
        "conversation_id": conversation_id,
    }
    assert setup.agent.histories == [
        [],
        ["First question?", "Answer to: First question?"],
    ]


def test_lost_checkpoint_is_restored_from_the_turns(setup):

    conversation_id = setup.ask("First question?").json()["conversation_id"]
    setup.ask("Second question?", conversation_id)
    setup.checkpointer.delete_thread(conversation_id)

    setup.ask("Third question?", conversation_id)

    assert setup.agent.histories[-1] == [
        "First question?",
        "Answer to: First question?",
        "Second question?",
        "Answer to: Second question?",
    ]


class ServiceContextExtractor:
    """Names the passport service for a question that mentions it, and nothing for any other."""

    def extract(self, previous, question, previous_question=None, timeout=None):

        update = (
            ContextUpdate(active_service="passport renewal")
            if "passport" in question
            else ContextUpdate()
        )

        return update


def test_context_is_saved_with_the_answer_and_restored_after_a_lost_checkpoint():

    setup = MemorySetup(context_extractor=ServiceContextExtractor())
    with setup.client:
        conversation_id = setup.ask("How do I renew my passport?").json()[
            "conversation_id"
        ]
        setup.checkpointer.delete_thread(conversation_id)

        response = setup.ask("How long does it take?", conversation_id)

    # PostgreSQL holds the context with the completed turn, so the rebuilt memory still knows the
    # service

    assert response.status_code == 200
    assert (
        setup.store.latest_context(conversation_id)["active_service"]
        == "passport renewal"
    )
    assert setup.agent.contexts[-1].active_service == "passport renewal"


def test_another_worker_or_a_restarted_api_continues_the_conversation(setup):

    conversation_id = setup.ask("First question?").json()["conversation_id"]
    setup.store.errors["recent_turns"] = AssertionError(
        "the checkpoint is shared, so the turns are not read"
    )

    # Same database, new process: nothing is kept in the API's memory

    other = MemorySetup(
        agent=setup.agent, store=setup.store, checkpointer=setup.checkpointer
    )
    with other.client:
        response = other.ask("What about it?", conversation_id)

    assert response.status_code == 200
    assert setup.agent.histories[-1] == [
        "First question?",
        "Answer to: First question?",
    ]


def test_only_the_latest_checkpoint_is_kept(setup):

    conversation_id = setup.ask("First question?").json()["conversation_id"]
    for question in ("Second question?", "Third question?"):
        setup.ask(question, conversation_id)

    assert setup.checkpointer.checkpoint_count(conversation_id) == 1


def test_memory_keeps_only_the_last_answered_turns():

    short = MemorySetup(max_turns=2)
    with short.client:
        conversation_id = short.ask("Question 1?").json()["conversation_id"]
        for number in range(2, 5):
            short.ask(f"Question {number}?", conversation_id)

    assert short.agent.histories[-1] == [
        "Question 2?",
        "Answer to: Question 2?",
        "Question 3?",
        "Answer to: Question 3?",
    ]


def test_checkpoint_read_failure_is_503_and_the_retry_works(setup):

    conversation_id = setup.ask("First question?").json()["conversation_id"]
    setup.checkpointer.errors["get_tuple"] = RuntimeError("secret database detail")

    failed = setup.ask("What about it?", conversation_id)
    setup.checkpointer.errors.clear()
    retried = setup.ask("What about it?", conversation_id)

    assert failed.status_code == 503
    assert "secret" not in failed.text
    assert retried.status_code == 200
    assert setup.store.statuses(conversation_id) == ["completed", "completed"]
    assert setup.agent.histories[-1] == [
        "First question?",
        "Answer to: First question?",
    ]


def test_checkpoint_save_failure_is_503_and_the_turn_fails(setup):

    conversation_id = setup.ask("First question?").json()["conversation_id"]
    setup.checkpointer.errors["put"] = RuntimeError("synthetic database error")

    response = setup.ask("What about it?", conversation_id)

    assert response.status_code == 503
    assert setup.store.statuses(conversation_id) == ["completed", "failed"]


def test_unreadable_checkpoint_is_rebuilt_from_the_turns(setup):

    # A checkpoint sealed with a key that is no longer in the key ring

    serde = setup.checkpointer.serde
    setup.checkpointer.serde = make_serializer(key_id=2, key=bytes(32))
    conversation_id = setup.ask("First question?").json()["conversation_id"]
    setup.checkpointer.serde = serde

    response = setup.ask("What about it?", conversation_id)

    assert response.status_code == 200
    assert setup.agent.histories[-1] == [
        "First question?",
        "Answer to: First question?",
    ]


def test_conversations_do_not_mix(setup):

    first = setup.ask("First conversation?").json()["conversation_id"]
    second = setup.ask("Second conversation?").json()["conversation_id"]

    setup.ask("Follow-up?", second)

    assert first != second
    assert setup.agent.histories[-1] == [
        "Second conversation?",
        "Answer to: Second conversation?",
    ]


def test_another_citizens_conversation_is_404_and_the_graph_is_not_run(setup):

    conversation_id = setup.ask("First question?").json()["conversation_id"]

    response = setup.ask("Let me in?", conversation_id, citizen=OTHER_CITIZEN)

    assert response.status_code == 404
    assert len(setup.agent.histories) == 1


def test_unknown_conversation_is_404(setup):

    response = setup.ask("First question?", CONVERSATION_ID)

    assert response.status_code == 404
    assert setup.agent.histories == []


def test_same_question_still_pending_is_409_with_retry_after(setup):

    started = setup.conversations.start(CITIZEN, None, "First question?")

    response = setup.ask("First question?", started.conversation_id)

    assert response.status_code == 409
    assert response.headers["Retry-After"] == "2"
    assert setup.agent.histories == []


def test_quick_repeat_gets_the_stored_answer_without_the_model(setup):

    conversation_id = setup.ask("First question?").json()["conversation_id"]

    response = setup.ask("First question?", conversation_id)

    assert response.json() == {
        "answer": "Answer to: First question?",
        "conversation_id": conversation_id,
    }
    assert len(setup.agent.histories) == 1
    assert setup.store.statuses(conversation_id) == ["completed"]


def test_failed_answer_is_503_and_the_retry_reuses_the_turn():

    failing = MemorySetup(
        agent=RecordingKnowledgeAgent(errors=[LLMTimeoutError("down"), None])
    )
    with failing.client:
        started = failing.conversations.start(CITIZEN, None, "Opening question?")
        failing.conversations.complete(started, "Opening answer.")
        conversation_id = started.conversation_id

        failed = failing.ask("First question?", conversation_id)
        retried = failing.ask("First question?", conversation_id)

    assert failed.status_code == 503
    assert retried.json()["answer"] == "Answer to: First question?"
    assert failing.store.statuses(conversation_id) == ["completed", "completed"]
    assert failing.agent.histories[-1] == ["Opening question?", "Opening answer."]


def test_invalid_question_advice_is_shown_but_not_kept():

    invalid = MemorySetup(
        agent=RecordingKnowledgeAgent(
            errors=[InvalidQuestionError(LONG_QUESTION_REPLY)]
        )
    )
    with invalid.client:
        response = invalid.ask("Too long?")

    conversation_id = response.json()["conversation_id"]
    assert response.json() == {
        "answer": LONG_QUESTION_REPLY,
        "conversation_id": conversation_id,
    }
    assert invalid.store.statuses(conversation_id) == ["failed"]
    assert invalid.conversations.restore(conversation_id)["messages"] == []


def test_answer_that_cannot_be_saved_is_503_and_deletes_the_checkpoint(setup):

    conversation_id = setup.ask("First question?").json()["conversation_id"]
    setup.store.errors["complete_turn"] = RuntimeError("synthetic database error")

    response = setup.ask("Second question?", conversation_id)

    assert response.status_code == 503
    assert (
        setup.checkpointer.get_tuple({"configurable": {"thread_id": conversation_id}})
        is None
    )


def test_unsaved_answer_is_never_remembered_even_when_its_delete_failed(setup):

    conversation_id = setup.ask("First question?").json()["conversation_id"]
    setup.store.errors["complete_turn"] = RuntimeError("synthetic database error")
    setup.checkpointer.errors["delete_thread"] = RuntimeError(
        "synthetic database error"
    )
    setup.ask("Unsaved question?", conversation_id)
    setup.store.errors.clear()
    setup.checkpointer.errors.clear()

    setup.ask("Next question?", conversation_id)

    # The checkpoint still holds the unsaved turn, but its tag is not the newest answered turn

    assert setup.agent.histories[-1] == [
        "First question?",
        "Answer to: First question?",
    ]


def test_conversation_store_down_is_503_without_details(setup):

    setup.store.errors["start_turn"] = RuntimeError("secret database detail")

    response = setup.ask("First question?")

    assert response.status_code == 503
    assert "secret" not in response.text
    assert setup.agent.histories == []


def test_graph_crash_fails_the_turn():

    crashing = MemorySetup()
    with crashing.client:
        crashing.app.state.memory_graph = FakeGraph(
            error=RuntimeError("secret internal detail")
        )
        response = crashing.ask("First question?")

    assert response.status_code == 503
    conversation_ids = list(crashing.store.conversations_by_id)
    assert crashing.store.statuses(conversation_ids[0]) == ["failed"]


def test_conversations_are_closed_when_the_api_stops():

    created = MemorySetup()
    with created.client:
        created.client.get("/health")

    assert created.store.closed


def test_no_content_or_citizen_is_logged(caplog, setup):

    with caplog.at_level(logging.DEBUG):
        conversation_id = setup.ask("Synthetic secret question?").json()[
            "conversation_id"
        ]
        setup.ask("Synthetic secret follow-up?", conversation_id)

    assert "Synthetic secret" not in caplog.text
    assert CITIZEN not in caplog.text


# Settings


def test_bearer_settings_load():

    settings = load_api_settings(
        environ={"AGENT_API_AUTH_MODE": "bearer", "AGENT_API_TOKEN": TEST_TOKEN}
    )

    assert settings.token.get_secret_value() == TEST_TOKEN


@pytest.mark.parametrize(
    "environ",
    [
        {},
        {"AGENT_API_AUTH_MODE": "basic", "AGENT_API_TOKEN": TEST_TOKEN},
        {"AGENT_API_AUTH_MODE": "bearer"},
        {"AGENT_API_AUTH_MODE": "bearer", "AGENT_API_TOKEN": "too-short"},
        {"AGENT_API_AUTH_MODE": "bearer", "AGENT_API_TOKEN": "has a space " + "x" * 32},
        {"AGENT_API_AUTH_MODE": "none", "AGENT_API_TOKEN": TEST_TOKEN},
    ],
)
def test_invalid_settings_are_rejected(environ):

    with pytest.raises(AgentAPIConfigError):
        load_api_settings(environ=environ)


def test_settings_errors_never_hold_the_token():

    with pytest.raises(AgentAPIConfigError) as error:
        load_api_settings(
            environ={"AGENT_API_AUTH_MODE": "none", "AGENT_API_TOKEN": TEST_TOKEN}
        )

    assert TEST_TOKEN not in str(error.value)


def test_memory_chat_stream_accept_uses_transactional_json_fallback(setup):
    response = setup.client.post(
        CHAT_PATH,
        json={"message": "Synthetic question?"},
        headers={**AUTH, "Accept": "application/x-ndjson"},
    )
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("application/json")
    result = response.json()
    assert result["answer"] == "Answer to: Synthetic question?"
    assert setup.store.statuses(result["conversation_id"]) == ["completed"]
    rejected = setup.client.post(
        CHAT_PATH,
        json={
            "message": "Other citizen?",
            "conversation_id": result["conversation_id"],
        },
        headers={
            **AUTH,
            "X-GovAI-Citizen": OTHER_CITIZEN,
            "Accept": "application/x-ndjson",
        },
    )
    assert rejected.status_code == 404
    assert setup.store.statuses(result["conversation_id"]) == ["completed"]


# Summary of older turns


class ListingSummarizer:
    """Summarizes by listing the questions (or raises the queued errors in turn), and records each
    batch.
    """

    def __init__(self, errors=()):

        self.errors = list(errors)
        self.batches = []

    def summarize(self, previous_summary, turns, timeout=None):

        questions = []
        for turn in turns:
            questions.append(turn[0].content)
        self.batches.append(questions)

        error = self.errors.pop(0) if self.errors else None
        if error is not None:
            raise error

        summary = f"{previous_summary or ''} Summary of: {', '.join(questions)}".strip()

        return summary


def ask_many(setup, first, count, conversation_id=None):

    # Questions Q<first>? onwards in one conversation; returns its ID

    for number in range(first, first + count):
        response = setup.ask(f"Q{number}?", conversation_id)
        assert response.status_code == 200
        conversation_id = response.json()["conversation_id"]

    return conversation_id


def test_summary_is_saved_with_the_answer_and_restored_after_a_lost_checkpoint():

    summarizer = ListingSummarizer()
    setup = MemorySetup(max_turns=2, summarizer=summarizer)
    with setup.client:
        conversation_id = ask_many(setup, 0, 7)
        setup.checkpointer.delete_thread(conversation_id)

        ask_many(setup, 7, 1, conversation_id)

    # PostgreSQL holds the summary with the completed turn; the rebuild skips the turns it covers

    assert (
        setup.store.latest_context(conversation_id)["conversation_summary"]
        == "Summary of: Q0?, Q1?, Q2?, Q3?, Q4?"
    )
    assert (
        setup.agent.contexts[-1].conversation_summary
        == "Summary of: Q0?, Q1?, Q2?, Q3?, Q4?"
    )
    assert setup.agent.histories[-1] == [
        "Q5?",
        "Answer to: Q5?",
        "Q6?",
        "Answer to: Q6?",
    ]


def test_batch_is_never_summarized_twice_across_checkpoint_rebuilds():

    summarizer = ListingSummarizer()
    setup = MemorySetup(max_turns=2, summarizer=summarizer)
    with setup.client:
        conversation_id = ask_many(setup, 0, 7)
        for first in (7, 12):
            setup.checkpointer.delete_thread(conversation_id)
            ask_many(setup, first, 5, conversation_id)

    assert summarizer.batches == [
        ["Q0?", "Q1?", "Q2?", "Q3?", "Q4?"],
        ["Q5?", "Q6?", "Q7?", "Q8?", "Q9?"],
        ["Q10?", "Q11?", "Q12?", "Q13?", "Q14?"],
    ]
    assert (
        setup.store.latest_context(conversation_id)["conversation_summary"].count("Q5?")
        == 1
    )


def test_turns_waiting_for_a_failed_summary_are_restored_and_retried():

    summarizer = ListingSummarizer(errors=[LLMTimeoutError("slow")])
    setup = MemorySetup(max_turns=2, summarizer=summarizer)
    with setup.client:
        conversation_id = ask_many(setup, 0, 7)
        setup.checkpointer.delete_thread(conversation_id)

        ask_many(setup, 7, 1, conversation_id)

    # The failed summary changed nothing, so the rebuild brings back every turn and the retry covers
    # them

    assert len(setup.agent.histories[-1]) == 2 * 7
    assert summarizer.batches == [
        ["Q0?", "Q1?", "Q2?", "Q3?", "Q4?"],
        ["Q0?", "Q1?", "Q2?", "Q3?", "Q4?"],
    ]
    assert (
        setup.store.latest_context(conversation_id)["conversation_summary"]
        == "Summary of: Q0?, Q1?, Q2?, Q3?, Q4?"
    )


FIRST_BATCH = ["Q0?", "Q1?", "Q2?", "Q3?", "Q4?"]


def stored_summary(setup, conversation_id):

    # The summary PostgreSQL holds with the newest completed turn; None when there is none

    context = setup.store.latest_context(conversation_id) or {}
    summary = context.get("conversation_summary")

    return summary


def stored_turn_id(setup, question):

    # The turn ID the store gave the question

    for row in setup.store.turn_rows:
        if row["question"] == question:
            return row["turn_id"]

    return None


def test_turns_trimmed_while_the_summary_failed_are_summarized_from_postgres():

    # Ten failed summaries let memory trim Q0 to Q3; PostgreSQL still has them

    summarizer = ListingSummarizer(errors=[LLMTimeoutError("slow")] * 10)
    setup = MemorySetup(max_turns=2, summarizer=summarizer)
    with setup.client:
        conversation_id = ask_many(setup, 0, 16)
        saved = setup.checkpointer.get_tuple(
            {"configurable": {"thread_id": conversation_id}}
        )
        oldest_remembered = saved.checkpoint["channel_values"]["messages"][0].content
        ask_many(setup, 16, 3, conversation_id)

    # Every attempt retried the oldest batch, then later batches follow without a gap

    assert oldest_remembered == "Q4?"
    assert summarizer.batches[:11] == [FIRST_BATCH] * 11
    summarized = []
    for batch in summarizer.batches[10:]:
        summarized.extend(batch)
    assert summarized == [f"Q{number}?" for number in range(15)]
    assert stored_summary(setup, conversation_id) == (
        "Summary of: Q0?, Q1?, Q2?, Q3?, Q4? Summary of: Q5?, Q6?, Q7?, Q8?, Q9? "
        "Summary of: Q10?, Q11?, Q12?, Q13?, Q14?"
    )
    assert setup.store.latest_context(conversation_id)[
        "summarized_through_turn_id"
    ] == stored_turn_id(setup, "Q14?")


def test_summary_does_not_advance_when_the_answer_is_not_saved():

    summarizer = ListingSummarizer()
    setup = MemorySetup(max_turns=2, summarizer=summarizer)
    with setup.client:
        conversation_id = ask_many(setup, 0, 6)

        # The seventh turn summarizes, but its answer cannot be saved

        setup.store.errors["complete_turn"] = RuntimeError("synthetic database error")
        failed = setup.ask("Q6?", conversation_id)
        setup.store.errors.clear()
        unsaved = stored_summary(setup, conversation_id)

        retried = setup.ask("Q6?", conversation_id)
        ask_many(setup, 7, 1, conversation_id)

    # The summary was lost with the answer, so the retry summarizes the same batch once more and no
    # other

    assert failed.status_code == 503
    assert unsaved is None
    assert retried.status_code == 200
    assert summarizer.batches == [FIRST_BATCH, FIRST_BATCH]
    assert (
        stored_summary(setup, conversation_id) == "Summary of: Q0?, Q1?, Q2?, Q3?, Q4?"
    )


def test_summary_does_not_advance_when_the_save_and_the_checkpoint_delete_both_fail():

    summarizer = ListingSummarizer()
    setup = MemorySetup(max_turns=2, summarizer=summarizer)
    with setup.client:
        conversation_id = ask_many(setup, 0, 6)

        # The checkpoint with the unsaved summary is left behind

        setup.store.errors["complete_turn"] = RuntimeError("synthetic database error")
        setup.checkpointer.errors["delete_thread"] = RuntimeError(
            "synthetic database error"
        )
        failed = setup.ask("Q6?", conversation_id)
        setup.store.errors.clear()
        setup.checkpointer.errors.clear()

        retried = setup.ask("Q6?", conversation_id)

    # The stale checkpoint is not used: the retry sees every saved turn and no summary

    assert failed.status_code == 503
    assert retried.status_code == 200
    assert (
        setup.agent.contexts[-1] is None
        or setup.agent.contexts[-1].conversation_summary is None
    )
    assert setup.agent.histories[-1][0] == "Q0?"
    assert len(setup.agent.histories[-1]) == 2 * 6
    assert summarizer.batches == [FIRST_BATCH, FIRST_BATCH]
    assert (
        stored_summary(setup, conversation_id) == "Summary of: Q0?, Q1?, Q2?, Q3?, Q4?"
    )


def test_failed_summary_keeps_the_previous_summary_in_postgres():

    summarizer = ListingSummarizer()
    setup = MemorySetup(max_turns=2, summarizer=summarizer)
    with setup.client:
        conversation_id = ask_many(setup, 0, 7)

        # The next batch is due at Q11 and fails

        summarizer.errors = [LLMTimeoutError("slow")]
        ask_many(setup, 7, 5, conversation_id)

    assert summarizer.batches == [FIRST_BATCH, ["Q5?", "Q6?", "Q7?", "Q8?", "Q9?"]]
    assert (
        stored_summary(setup, conversation_id) == "Summary of: Q0?, Q1?, Q2?, Q3?, Q4?"
    )
    assert setup.store.latest_context(conversation_id)[
        "summarized_through_turn_id"
    ] == stored_turn_id(setup, "Q4?")


def test_memory_stays_bounded_while_the_summary_keeps_failing():

    summarizer = ListingSummarizer(errors=[LLMTimeoutError("slow")] * 100)
    setup = MemorySetup(max_turns=2, summarizer=summarizer)
    with setup.client:
        conversation_id = ask_many(setup, 0, 30)

    # Memory keeps the window and the pending turns; PostgreSQL keeps every turn

    saved = setup.checkpointer.get_tuple(
        {"configurable": {"thread_id": conversation_id}}
    )
    assert len(saved.checkpoint["channel_values"]["messages"]) <= 2 * (
        2 + SUMMARY_PENDING_TURNS
    )
    assert setup.store.statuses(conversation_id) == ["completed"] * 30
    assert stored_summary(setup, conversation_id) is None


def test_history_never_shows_turn_ids(setup):

    conversation_id = setup.ask("First question?").json()["conversation_id"]

    response = setup.client.get(
        f"{CONVERSATIONS_PATH}/{conversation_id}/turns", headers=AUTH
    )

    assert set(response.json()["turns"][0]) == {
        "seq",
        "question",
        "answer",
        "created_at",
        "answered_at",
    }


# Request lifecycle: deadline, message IDs, one question at a time

MESSAGE_ID = "8d0c5a8e-2f4b-4c1a-9e3d-7b6a5f4e3d2c"
OTHER_MESSAGE_ID = "1a2b3c4d-5e6f-4a7b-8c9d-0e1f2a3b4c5d"


class DeadlineRecordingGraph(FakeGraph):
    """A FakeGraph that keeps the time left on the deadline it was given."""

    def invoke(self, state, config=None, **kwargs):

        self.time_left = config["configurable"]["deadline"].remaining()

        return super().invoke(state, config=config, **kwargs)


def test_core_services_budget_shortens_the_deadline():

    graph = DeadlineRecordingGraph(answered())

    post(make_client(graph), headers={**AUTH, "X-GovAI-Budget-Ms": "12000"})

    assert 11 < graph.time_left <= 12


def test_without_a_budget_the_agents_own_deadline_is_used():

    graph = DeadlineRecordingGraph(answered())

    post(make_client(graph))

    assert 24 < graph.time_left <= 25


def test_message_longer_than_the_search_accepts_is_refused_with_422():

    graph = FakeGraph(answered())

    response = post(make_client(graph), body={"message": "x" * 1001})

    assert response.status_code == 422
    assert graph.calls == []


def ask_named(setup, question, conversation_id, message_id):

    # A question as the newer apps send it: their own conversation and message IDs

    body = {
        "message": question,
        "conversation_id": conversation_id,
        "message_id": message_id,
    }
    response = setup.client.post(CHAT_PATH, json=body, headers=AUTH)

    return response


def test_first_message_with_app_ids_creates_the_conversation(setup):

    response = ask_named(setup, "First question?", CONVERSATION_ID, MESSAGE_ID)

    assert response.status_code == 200
    assert response.json() == {
        "answer": "Answer to: First question?",
        "conversation_id": CONVERSATION_ID,
    }
    assert setup.listed() == [CONVERSATION_ID]


def test_retried_first_message_is_answered_once_and_makes_one_conversation(setup):

    first = ask_named(setup, "First question?", CONVERSATION_ID, MESSAGE_ID)
    retried = ask_named(setup, "First question?", CONVERSATION_ID, MESSAGE_ID)

    assert retried.status_code == 200
    assert retried.json() == first.json()
    assert len(setup.agent.histories) == 1
    assert setup.listed() == [CONVERSATION_ID]
    assert setup.store.statuses(CONVERSATION_ID) == ["completed"]


def test_retry_after_a_failure_reopens_the_same_turn():

    failing = MemorySetup(
        agent=RecordingKnowledgeAgent(errors=[LLMTimeoutError("slow")])
    )
    with failing.client:
        failed = ask_named(failing, "First question?", CONVERSATION_ID, MESSAGE_ID)
        retried = ask_named(failing, "First question?", CONVERSATION_ID, MESSAGE_ID)

    assert failed.status_code == 503
    assert retried.status_code == 200
    assert failing.store.statuses(CONVERSATION_ID) == ["completed"]


def test_another_citizens_conversation_id_cannot_be_used_even_with_a_message_id(setup):

    ask_named(setup, "First question?", CONVERSATION_ID, MESSAGE_ID)

    body = {
        "message": "Their question?",
        "conversation_id": CONVERSATION_ID,
        "message_id": OTHER_MESSAGE_ID,
    }
    response = setup.client.post(
        CHAT_PATH, json=body, headers={**AUTH, "X-GovAI-Citizen": OTHER_CITIZEN}
    )

    assert response.status_code == 404
    assert setup.store.owns(CITIZEN, CONVERSATION_ID)


def test_a_retry_while_the_question_is_still_answered_is_busy(setup):

    setup.conversations.start(CITIZEN, CONVERSATION_ID, "First question?", MESSAGE_ID)

    response = ask_named(setup, "First question?", CONVERSATION_ID, MESSAGE_ID)

    assert response.status_code == 409
    assert response.headers["Retry-After"] == "2"


def test_a_different_question_waits_while_one_is_answered(setup):

    setup.conversations.start(CITIZEN, CONVERSATION_ID, "First question?", MESSAGE_ID)

    response = ask_named(setup, "Another question?", CONVERSATION_ID, OTHER_MESSAGE_ID)

    assert response.status_code == 409
    assert setup.agent.histories == []


def test_finished_request_logs_step_times_without_any_text(setup, caplog):

    caplog.set_level(logging.INFO)

    setup.ask("Synthetic secret question?")

    finished = [
        record
        for record in caplog.records
        if record.getMessage() == "chat request finished"
    ]
    assert finished[0].total_ms >= 0
    assert {"start", "restore", "save"} <= set(finished[0].steps_ms)
    assert "Synthetic secret" not in caplog.text


# Tracing privacy and the deadline setting

TRACING_ON = {
    "AGENT_API_AUTH_MODE": "bearer",
    "AGENT_API_TOKEN": TEST_TOKEN,
    "LANGSMITH_TRACING": "true",
}


@pytest.mark.parametrize(
    "extra",
    [
        {},
        {"LANGSMITH_HIDE_INPUTS": "true"},
        {"LANGSMITH_HIDE_INPUTS": "true", "LANGSMITH_HIDE_OUTPUTS": "false"},
    ],
)
def test_tracing_that_would_send_citizen_text_stops_startup(extra):

    with pytest.raises(AgentAPIConfigError) as error:
        load_api_settings(environ={**TRACING_ON, **extra})

    assert "LANGSMITH_HIDE_INPUTS" in str(error.value)


@pytest.mark.parametrize(
    "extra",
    [
        {"LANGSMITH_HIDE_INPUTS": "true", "LANGSMITH_HIDE_OUTPUTS": "true"},
        {"LANGSMITH_ALLOW_CONTENT": "true"},
        {"LANGSMITH_TRACING": "false"},
    ],
)
def test_hidden_allowed_or_disabled_tracing_starts(extra):

    settings = load_api_settings(environ={**TRACING_ON, **extra})

    assert settings.auth_mode == "bearer"


def test_deadline_setting_is_read_and_bounded():

    environ = {"AGENT_API_AUTH_MODE": "bearer", "AGENT_API_TOKEN": TEST_TOKEN}

    assert (
        load_api_settings(
            environ={**environ, "AGENT_REQUEST_DEADLINE_SECONDS": "20"}
        ).request_deadline_seconds
        == 20
    )
    with pytest.raises(AgentAPIConfigError):
        load_api_settings(environ={**environ, "AGENT_REQUEST_DEADLINE_SECONDS": "60"})
