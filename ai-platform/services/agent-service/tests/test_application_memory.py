"""An application through the API with memory: a failed turn keeps the flow, and history keeps the card and choices."""

import pytest
from application_fakes import FORM_ID, TICKET, make_flow, make_provider
from fake_checkpointer import FakeCheckpointer
from fake_conversations import FakeConversationStore
from fastapi.testclient import TestClient
from test_api import AUTH, TEST_TOKEN
from test_application_routing import FakeKnowledgeAgent, FakeSmallTalk

from app.agents.application_agent.ports import ToolRejectedError, ToolUnavailableError
from app.agents.application_agent.replies import (
    CONSENT_OPTIONS,
    REVIEW_OPTIONS,
    SERVICE_DOWN_REPLY,
    SERVICE_REFUSED_REPLY,
)
from app.agents.application_agent.schemas import ApplicationTurn, CardField, DraftCard
from app.agents.orchestrator.prompts import ROUTE_DESCRIPTIONS
from app.agents.orchestrator.router import Router
from app.agents.orchestrator.workflow import build_graph
from app.api.auth import CITIZEN_TICKET_HEADER
from app.api.config import AgentAPISettings
from app.api.conversations import CONVERSATIONS_PATH
from app.api.main import CHAT_PATH, create_app
from app.conversations.service import ConversationService

DRAFT_ID = "123e4567-e89b-42d3-a456-426614174000"
CONSENT_FLOW = make_flow(stage="consent", draft_id=None, consent=None)
REVIEW_FLOW = make_flow(stage="review", draft_id=DRAFT_ID)
CARD = DraftCard(draft_id=DRAFT_ID, title="TIN registration", fields=[CardField(name="email", label="Email address")])


# Fakes

class ScriptedAgent:
    """Plays one scripted step per turn, a turn or an error, and records the flow each turn got."""

    def __init__(self, steps):

        self.steps = list(steps)
        self.flows = []

    def handle(self, message, flow, tools, deadline=None, request_id=None):

        self.flows.append(flow)
        step = self.steps.pop(0)
        if isinstance(step, Exception):
            raise step

        return step


# Builders

class ApplicationSetup:
    """The API with the real graph, the conversation service, the fake store and checkpointer, and the scripted agent."""

    def __init__(self, steps):

        self.agent = ScriptedAgent(steps)
        self.store = FakeConversationStore()
        checkpointer = FakeCheckpointer()
        self.conversations = ConversationService(self.store, checkpointer, 6, 90, 600)
        memory_graph = build_graph(
            FakeKnowledgeAgent(),
            checkpointer=checkpointer,
            small_talk=FakeSmallTalk(),
            turn_source=self.conversations,
            router=Router(make_provider(["application"]), ROUTE_DESCRIPTIONS),
            application_agent=self.agent,
            application_tools_factory=lambda ticket: "tools",
        )
        settings = AgentAPISettings(auth_mode="bearer", token=TEST_TOKEN, structured_blocks=True)
        app = create_app(graph=build_graph(FakeKnowledgeAgent()), settings=settings, memory_graph=memory_graph, conversations=self.conversations)
        self.client = TestClient(app)

    def ask(self, message, conversation_id=None):

        body = {"message": message}
        if conversation_id is not None:
            body["conversation_id"] = conversation_id
        response = self.client.post(CHAT_PATH, json=body, headers={**AUTH, CITIZEN_TICKET_HEADER: TICKET})

        return response

    def history(self, conversation_id):

        response = self.client.get(f"{CONVERSATIONS_PATH}/{conversation_id}/turns", headers=AUTH)

        return response.json()["turns"]


def consent_turn():

    turn = ApplicationTurn(reply="May I use your saved details?", outcome="consent", flow=CONSENT_FLOW, options=list(CONSENT_OPTIONS))

    return turn


def review_turn():

    turn = ApplicationTurn(
        reply="Your application is filled in. Please check it.",
        outcome="draft_ready",
        flow=REVIEW_FLOW,
        draft_id=DRAFT_ID,
        options=list(REVIEW_OPTIONS),
        card=CARD,
    )

    return turn


def block_types(blocks):

    types = []
    for block in blocks or []:
        types.append(block["type"])

    return types


# Tests

@pytest.mark.parametrize(("error", "reply"), [(ToolUnavailableError("x"), SERVICE_DOWN_REPLY), (ToolRejectedError("x"), SERVICE_REFUSED_REPLY)])
def test_failed_turn_says_what_failed_and_the_next_turn_continues_the_application(error, reply):

    setup = ApplicationSetup([consent_turn(), error, review_turn()])
    with setup.client:
        first = setup.ask("I want a TIN")
        conversation_id = first.json()["conversation_id"]
        failed = setup.ask("yes", conversation_id)
        again = setup.ask("yes please", conversation_id)

    # The failure is shown, not kept; the next turn gets the flow of the last answered turn
    assert failed.status_code == 200
    assert failed.json()["answer"] == reply
    assert setup.store.statuses(conversation_id) == ["completed", "failed", "completed"]
    assert setup.agent.flows[1] == CONSENT_FLOW
    assert setup.agent.flows[2] == CONSENT_FLOW
    assert again.json()["answer"] == review_turn().reply


def test_history_shows_the_card_and_choices_of_an_application_turn():

    setup = ApplicationSetup([consent_turn(), review_turn()])
    with setup.client:
        conversation_id = setup.ask("I want a TIN").json()["conversation_id"]
        setup.ask("yes", conversation_id)
        turns = setup.history(conversation_id)

    assert block_types(turns[0]["blocks"]) == ["text", "clarification"]
    assert block_types(turns[1]["blocks"]) == ["text", "application_draft", "clarification"]
    card = turns[1]["blocks"][1]
    assert card["draft_id"] == DRAFT_ID
    options = []
    for option in turns[1]["blocks"][2]["options"]:
        options.append(option["label"])
    assert options == list(REVIEW_OPTIONS)


def test_quick_repeat_replays_the_card_and_choices():

    setup = ApplicationSetup([consent_turn(), review_turn()])
    with setup.client:
        conversation_id = setup.ask("I want a TIN").json()["conversation_id"]
        first = setup.ask("yes", conversation_id)
        repeat = setup.ask("yes", conversation_id)

    # The stored answer comes back with its card; the agent is not asked again
    assert repeat.json()["answer"] == first.json()["answer"]
    assert block_types(repeat.json()["blocks"]) == ["text", "application_draft", "clarification"]
    assert len(setup.agent.flows) == 2


def test_saved_parts_hold_no_values_and_end_with_the_application():

    cancelled = ApplicationTurn(reply="I've stopped this application. Nothing has been submitted.", outcome="cancelled")
    setup = ApplicationSetup([consent_turn(), cancelled])
    with setup.client:
        conversation_id = setup.ask("I want a TIN").json()["conversation_id"]
        setup.ask("cancel", conversation_id)

    # The first turn keeps the flow and choices; the cancelled one has no application part
    first, second = setup.store.answered_rows(conversation_id)[::-1]
    assert first["application"] == {"flow": CONSENT_FLOW.model_dump(), "options": list(CONSENT_OPTIONS)}
    assert second.get("application") is None
    assert FORM_ID in str(first["application"])
