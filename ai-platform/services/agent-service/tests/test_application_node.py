"""Tests for ApplicationAgentNode with a fake Application Agent."""

import pytest
from application_fakes import TICKET, FakeAgent, make_flow
from langchain_core.messages import HumanMessage

from app.agents.application_agent.ports import ToolRejectedError, ToolUnavailableError
from app.agents.application_agent.schemas import ApplicationTurn
from app.agents.orchestrator.application_node import ApplicationAgentNode
from app.agents.orchestrator.constants import (
    ASSISTANT_UNAVAILABLE_REPLY,
    FAILURE_INVALID_QUESTION,
    FAILURE_UNAVAILABLE,
)
from app.agents.validation import EMPTY_QUESTION_REPLY
from app.intent.models import INTENT_SERVICE_REQUEST
from app.llm.exceptions import LLMTimeoutError

CONFIG = {"configurable": {"citizen_ticket": TICKET}, "metadata": {"request_id": "r1"}}
STATE = {"messages": [HumanMessage(content="I want a TIN")]}


# Fakes

class FakeToolsFactory:
    """Records the tickets it is called with and returns a marker object."""

    def __init__(self):

        self.tickets = []
        self.tools = object()

    def __call__(self, ticket):

        self.tickets.append(ticket)

        return self.tools


# Builders

def make_turn(flow=None, reply="Please tell me your email address."):

    turn = ApplicationTurn(reply=reply, outcome="asked", flow=flow, draft_id="d1")

    return turn


def make_node(agent=None):

    agent = agent or FakeAgent(turn=make_turn(make_flow()))
    factory = FakeToolsFactory()
    node = ApplicationAgentNode(agent, factory)

    return node, agent, factory


# Ticket

def test_missing_ticket_answers_unavailable_without_calling_anything(caplog):

    node, agent, factory = make_node()

    update = node(STATE, {"metadata": {"request_id": "r1"}})

    assert update["reply"].content == ASSISTANT_UNAVAILABLE_REPLY
    assert update["failure"] == FAILURE_UNAVAILABLE
    assert factory.tickets == []
    assert agent.calls == []
    assert "application" not in update
    assert TICKET not in caplog.text


def test_ticket_opens_the_tools_and_the_message_is_cleaned(caplog):

    node, agent, factory = make_node()
    state = {"messages": [HumanMessage(content="  I   want  a TIN ")]}

    node(state, CONFIG)

    assert factory.tickets == [TICKET]
    call = agent.calls[0]
    assert call["message"] == "I want a TIN"
    assert call["flow"] is None
    assert call["tools"] is factory.tools
    assert call["request_id"] == "r1"
    assert TICKET not in caplog.text


# Flow in state

def test_valid_flow_in_state_is_given_to_the_agent():

    node, agent, _ = make_node()

    node({**STATE, "application": make_flow().model_dump()}, CONFIG)

    assert agent.calls[0]["flow"] == make_flow()


@pytest.mark.parametrize(
    "data",
    [
        {**make_flow().model_dump(), "pending_fields": []},
        {**make_flow().model_dump(), "extra": "x"},
        {**make_flow().model_dump(), "stage": "consent"},
    ],
)
def test_unreadable_flow_is_dropped(data):

    node, agent, _ = make_node()

    node({**STATE, "application": data}, CONFIG)

    assert agent.calls[0]["flow"] is None


# Errors

def test_whitespace_message_gets_the_empty_question_reply():

    node, _, _ = make_node()

    update = node({"messages": [HumanMessage(content="   ")]}, CONFIG)

    assert update["reply"].content == EMPTY_QUESTION_REPLY
    assert update["failure"] == FAILURE_INVALID_QUESTION


@pytest.mark.parametrize("error", [ToolUnavailableError("x"), ToolRejectedError("x"), LLMTimeoutError("x")])
def test_agent_errors_answer_unavailable(error, caplog):

    node, _, _ = make_node(FakeAgent(error=error))

    update = node(STATE, CONFIG)

    assert update["reply"].content == ASSISTANT_UNAVAILABLE_REPLY
    assert update["failure"] == FAILURE_UNAVAILABLE
    assert "application" not in update
    assert TICKET not in caplog.text


def test_unexpected_error_is_not_caught():

    node, _, _ = make_node(FakeAgent(error=RuntimeError("x")))

    with pytest.raises(RuntimeError):
        node(STATE, CONFIG)


# Success

def test_turn_with_a_flow_updates_the_state():

    turn = make_turn(make_flow())
    node, _, _ = make_node(FakeAgent(turn=turn))

    update = node(STATE, CONFIG)

    assert update["application"] == turn.flow.model_dump()
    assert update["intent"] == INTENT_SERVICE_REQUEST
    assert update["failure"] is None
    assert update["knowledge_answer"] is None
    assert update["reply"].content == turn.reply
    assert update["messages"] == [update["reply"]]


def test_turn_without_a_flow_clears_the_application():

    node, _, _ = make_node(FakeAgent(turn=make_turn(None)))

    update = node(STATE, CONFIG)

    assert update["application"] is None
