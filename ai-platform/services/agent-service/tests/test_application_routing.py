"""Tests for the Application Agent's route, intent skip and graph wiring."""

from application_fakes import FORM_ID, TICKET, FakeAgent, make_flow, make_provider
from fake_checkpointer import FakeCheckpointer
from langchain_core.messages import HumanMessage

from app.agents.application_agent.choices import UPLOAD_DONE_MESSAGE
from app.agents.application_agent.schemas import ApplicationTurn
from app.agents.knowledge_agent.schemas import KnowledgeAnswer
from app.agents.orchestrator.constants import (
    APPLICATION_AGENT_NODE,
    ROUTE_APPLICATION,
    ROUTE_KNOWLEDGE,
)
from app.agents.orchestrator.memory_nodes import IntentNode
from app.agents.orchestrator.prompts import (
    APPLICATION_ROUTE_DESCRIPTION,
    ROUTE_DESCRIPTIONS,
)
from app.agents.orchestrator.router import Router, build_router_messages
from app.agents.orchestrator.small_talk import SmallTalkAnswer
from app.agents.orchestrator.workflow import build_graph
from app.intent.models import INTENT_SERVICE_REQUEST

# Fakes

class FakeKnowledgeAgent:
    """Answers like KnowledgeAgent.answer and records each call."""

    def __init__(self):

        self.calls = []

    def answer(self, question, request_id=None, history=(), context=None, deadline=None, search_query=None):

        self.calls.append(question)
        answer = KnowledgeAnswer(answer=f"Answer to: {question}", scope="govai_documents", prompt_version="v2")

        return answer


class FakeSmallTalk:
    """Answers like SmallTalkResponder.answer."""

    def answer(self, question, request_id=None, history=()):

        answer = SmallTalkAnswer(answer=f"Small talk to: {question}", prompt_version="v1")

        return answer


class FakeIntentRouter:
    """Records each decide() call; the tests expect none."""

    def __init__(self):

        self.calls = []

    def decide(self, question, **kwargs):

        self.calls.append(question)

        raise AssertionError("The intent router must not be called")


# Builders

def application_router(provider=None):

    router = Router(provider or make_provider(), ROUTE_DESCRIPTIONS).with_routes({ROUTE_APPLICATION: APPLICATION_ROUTE_DESCRIPTION})

    return router


def make_turn(flow):

    turn = ApplicationTurn(reply="Please tell me your email address.", outcome="asked", flow=flow, draft_id="d1")

    return turn


def graph_nodes(**options):

    # The nodes of a graph built with the given wiring options
    graph = build_graph(FakeKnowledgeAgent(), small_talk=FakeSmallTalk(), **options)
    nodes = graph.get_graph().nodes

    return nodes


# Router

def test_with_routes_adds_the_application_route_to_a_copy():

    original = Router(make_provider(), ROUTE_DESCRIPTIONS)

    extended = original.with_routes({ROUTE_APPLICATION: APPLICATION_ROUTE_DESCRIPTION})

    assert ROUTE_APPLICATION in extended.routes
    assert ROUTE_APPLICATION not in original.routes


def test_failing_router_continues_an_application_that_waits():

    router = application_router(make_provider(fail=True))

    assert router.route("000000000V", pending_fields=["email"]) == ROUTE_APPLICATION
    assert router.route("000000000V") == ROUTE_KNOWLEDGE


def test_failing_router_without_the_application_route_uses_knowledge():

    router = Router(make_provider(fail=True), ROUTE_DESCRIPTIONS)

    assert router.route("000000000V", pending_fields=["email"]) == ROUTE_KNOWLEDGE


def test_router_message_names_the_pending_fields():

    messages = build_router_messages("x", [], ROUTE_DESCRIPTIONS, ["email"])

    assert "waiting for: email" in messages[1].content


def test_router_message_names_the_stage():

    messages = build_router_messages("yes", [], ROUTE_DESCRIPTIONS, None, "consent")

    assert "stage: consent" in messages[1].content
    assert "yes or no" in messages[1].content


def test_failing_router_continues_an_application_at_any_stage():

    router = application_router(make_provider(fail=True))

    assert router.route("yes", stage="choice") == ROUTE_APPLICATION


def test_upload_notice_is_routed_to_the_application_without_a_model_call():

    provider = make_provider(("knowledge",))
    router = application_router(provider)

    assert router.route(UPLOAD_DONE_MESSAGE, stage="fields", pending_fields=["email"]) == ROUTE_APPLICATION
    assert router.route(UPLOAD_DONE_MESSAGE) == ROUTE_APPLICATION
    assert provider.chat_model.received == []


def test_upload_notice_without_the_application_route_is_routed_normally():

    router = Router(make_provider(fail=True), ROUTE_DESCRIPTIONS)

    assert router.route(UPLOAD_DONE_MESSAGE) == ROUTE_KNOWLEDGE


# Intent

def test_upload_notice_skips_the_intent_router():

    intent_router = FakeIntentRouter()
    state = {"messages": [HumanMessage(content=UPLOAD_DONE_MESSAGE)]}

    update = IntentNode(intent_router)(state, {})

    assert update == {"intent": INTENT_SERVICE_REQUEST}
    assert intent_router.calls == []


def test_pending_application_skips_the_intent_router():

    intent_router = FakeIntentRouter()
    flows = [make_flow(), make_flow(stage="consent", consent=None)]

    for flow in flows:
        state = {"messages": [HumanMessage(content="0771234567")], "application": flow.model_dump()}

        update = IntentNode(intent_router)(state, {})

        assert update == {"intent": INTENT_SERVICE_REQUEST}

    assert intent_router.calls == []


# Graph wiring

def test_application_node_needs_all_four_parts():

    agent = FakeAgent(turn=make_turn(None))
    factory = lambda ticket: "tools-for-" + ticket
    parts = {
        "application_agent": agent,
        "application_tools_factory": factory,
        "checkpointer": FakeCheckpointer(),
        "router": Router(make_provider(), ROUTE_DESCRIPTIONS),
    }

    assert APPLICATION_AGENT_NODE in graph_nodes(**parts)
    for name in parts:
        fewer = dict(parts)
        del fewer[name]
        assert APPLICATION_AGENT_NODE not in graph_nodes(**fewer)


def test_flow_is_kept_between_turns_and_cleared_when_the_application_ends():

    agent = FakeAgent(turn=make_turn(make_flow()))
    graph = build_graph(
        FakeKnowledgeAgent(),
        checkpointer=FakeCheckpointer(),
        small_talk=FakeSmallTalk(),
        router=Router(make_provider(["application"]), ROUTE_DESCRIPTIONS),
        application_agent=agent,
        application_tools_factory=lambda ticket: "tools-for-" + ticket,
    )
    config = {"configurable": {"thread_id": "c1", "citizen_ticket": TICKET}}

    graph.invoke({"messages": [HumanMessage(content="I want a TIN")]}, config=config, durability="exit")
    graph.invoke({"messages": [HumanMessage(content="a.citizen@example.test")]}, config=config, durability="exit")

    assert agent.calls[0]["flow"] is None
    assert agent.calls[1]["flow"] == make_flow()
    assert agent.calls[1]["tools"] == "tools-for-" + TICKET

    agent.turn = make_turn(None)
    graph.invoke({"messages": [HumanMessage(content="thanks, done")]}, config=config, durability="exit")

    assert graph.get_state(config).values["application"] is None
    assert make_flow().form_id == FORM_ID
