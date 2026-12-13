"""Tests for the citizen ticket: reading the header, the run config, and keeping it out of checkpoint metadata."""

import pytest
from fastapi.testclient import TestClient
from langchain_core.messages import AIMessage, HumanMessage
from langgraph.checkpoint.base import get_checkpoint_metadata

from app.agents.knowledge_agent.schemas import KnowledgeAnswer
from app.agents.orchestrator.constants import CITIZEN_TICKET_KEY
from app.agents.orchestrator.workflow import build_graph
from app.api.auth import MAX_TICKET_LENGTH, read_citizen_ticket
from app.api.config import AgentAPISettings
from app.api.main import CHAT_PATH, create_app
from app.conversations.service import ConversationService
from app.tools.citizen_ticket import CitizenTicket
from fake_checkpointer import FakeCheckpointer
from fake_conversations import FakeConversationStore

TICKET = "synthetic-ticket-" + "x" * 30
TEST_TOKEN = "synthetic-service-token-0123456789abcdef"
AUTH = {"Authorization": f"Bearer {TEST_TOKEN}", "X-GovAI-Citizen": "11111111-2222-4333-8444-555555555555"}


# Fakes

class FakeRequest:
    """Only the headers of a request."""

    def __init__(self, headers):

        self.headers = headers


class FakeGraph:
    """Returns a fixed graph result and records each run."""

    def __init__(self, result=None):

        self.result = result
        self.calls = []

    def invoke(self, state, config=None, **kwargs):

        self.calls.append({"state": state, "config": config, **kwargs})

        return self.result


class FakeKnowledgeAgent:
    """Answers every question."""

    def answer(self, question, request_id=None, history=(), context=None, deadline=None, search_query=None):

        answer = KnowledgeAnswer(answer="Hand in form TF-1.", scope="govai_documents", prompt_version="v2")

        return answer


# Builders

def answered(answer="Hand in form TF-1."):

    result = {
        "messages": [AIMessage(content=answer)],
        "reply": AIMessage(content=answer),
        "knowledge_answer": {"answer": answer, "scope": "govai_documents", "prompt_version": "v2"},
        "failure": None,
    }

    return result


def memory_client(memory_graph):

    # The API with memory on, a fake memory graph and a fake conversation store
    conversations = ConversationService(FakeConversationStore(), FakeCheckpointer(), 6, 90, 600, 0)
    settings = AgentAPISettings(auth_mode="bearer", token=TEST_TOKEN)
    app = create_app(graph=FakeGraph(answered()), settings=settings, memory_graph=memory_graph, conversations=conversations)
    client = TestClient(app)

    return client


# Reading the header

def test_valid_header_gives_a_ticket_object():

    ticket = read_citizen_ticket(FakeRequest({"X-GovAI-Citizen-Ticket": TICKET}))

    assert isinstance(ticket, CitizenTicket)
    assert ticket.value == TICKET


@pytest.mark.parametrize("value", [None, "", "x" * (MAX_TICKET_LENGTH + 1), "has space"])
def test_missing_or_invalid_header_gives_none(value):

    headers = {} if value is None else {"X-GovAI-Citizen-Ticket": value}

    assert read_citizen_ticket(FakeRequest(headers)) is None


def test_ticket_text_never_shows_the_value():

    ticket = CitizenTicket(TICKET)

    assert TICKET not in repr(ticket)
    assert TICKET not in str(ticket)
    assert TICKET not in f"{ticket}"


def test_invalid_header_is_logged_without_its_value(caplog):

    read_citizen_ticket(FakeRequest({"X-GovAI-Citizen-Ticket": "has space"}))

    assert "citizen ticket invalid" in caplog.text
    assert "has space" not in caplog.text


# API to run config

def test_ticket_reaches_the_run_config_as_an_object():

    graph = FakeGraph(answered())
    client = memory_client(graph)

    with client:
        response = client.post(CHAT_PATH, json={"message": "Synthetic question?"}, headers={**AUTH, "X-GovAI-Citizen-Ticket": TICKET})

    assert response.status_code == 200
    call = graph.calls[0]
    ticket = call["config"]["configurable"][CITIZEN_TICKET_KEY]
    assert isinstance(ticket, CitizenTicket)
    assert ticket.value == TICKET
    assert TICKET not in str(call["config"]["metadata"])
    assert TICKET not in str(call["state"])


def test_no_header_means_no_ticket_in_the_run_config():

    graph = FakeGraph(answered())
    client = memory_client(graph)

    with client:
        client.post(CHAT_PATH, json={"message": "Synthetic question?"}, headers=AUTH)

    assert CITIZEN_TICKET_KEY not in graph.calls[0]["config"]["configurable"]


# Checkpoint metadata

def test_ticket_object_is_not_saved_in_checkpoint_metadata():

    checkpointer = FakeCheckpointer()
    graph = build_graph(FakeKnowledgeAgent(), checkpointer)
    config = {"configurable": {"thread_id": "c1", CITIZEN_TICKET_KEY: CitizenTicket(TICKET)}}

    graph.invoke({"messages": [HumanMessage(content="Synthetic question?")]}, config=config, durability="exit")

    saved = list(checkpointer.list({"configurable": {"thread_id": "c1"}}))
    assert len(saved) > 0
    for item in saved:
        assert TICKET not in str(item.metadata)
        assert CITIZEN_TICKET_KEY not in item.metadata


def test_a_plain_string_would_be_copied_into_metadata():

    metadata = get_checkpoint_metadata({"configurable": {CITIZEN_TICKET_KEY: "x"}}, {})

    assert CITIZEN_TICKET_KEY in metadata
