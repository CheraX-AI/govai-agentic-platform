"""Route validated input through agents, then check replies before saving memory.

START -> input_validation -> input_safety -> [intent/router/context] -> agent
-> response_validation -> [summarize] -> [remember] -> END.
"""

from langchain_core.runnables import RunnableLambda
from langgraph.graph import END, START, StateGraph

from app.agents.knowledge_agent.agent import create_knowledge_agent
from app.agents.orchestrator.application_node import ApplicationAgentNode
from app.agents.orchestrator.constants import (
    APPLICATION_AGENT_NODE,
    CONTEXT_UPDATE_NODE,
    INPUT_SAFETY_NODE,
    INPUT_VALIDATION_NODE,
    INTENT_NODE,
    KNOWLEDGE_AGENT_NODE,
    REMEMBER_NODE,
    RESPONSE_VALIDATION_NODE,
    ROUTE_APPLICATION,
    ROUTE_KNOWLEDGE,
    ROUTE_SMALL_TALK,
    ROUTER_NODE,
    SMALL_TALK_NODE,
    SUMMARIZE_NODE,
)
from app.agents.orchestrator.memory_nodes import (
    ContextUpdateNode,
    IntentNode,
    SummarizeNode,
)
from app.agents.orchestrator.nodes import (
    AgentNode,
    InputSafetyNode,
    InputValidationNode,
    KnowledgeAgentNode,
    RememberNode,
    ResponseValidationNode,
    has_failed,
)
from app.agents.orchestrator.prompts import (
    APPLICATION_ROUTE_DESCRIPTION,
    ROUTE_DESCRIPTIONS,
)
from app.agents.orchestrator.router import Router, RouterNode
from app.agents.orchestrator.small_talk import SmallTalkResponder
from app.agents.orchestrator.state import AgentState
from app.intent.models import INTENT_CHAT, INTENT_CLARIFY, INTENT_SERVICE_REQUEST
from app.llm.exceptions import LLMError
from app.llm.provider import load_llm_provider
from app.memory.config import DEFAULT_MAX_TURNS
from app.memory.window import SUMMARY_PENDING_TURNS
from app.tools.knowledge_rag_client import KnowledgeServiceError

# Errors that mean the Knowledge Agent cannot answer right now

KNOWLEDGE_UNAVAILABLE_ERRORS = (KnowledgeServiceError, LLMError)


# Public functions


def build_graph(
    knowledge_agent,
    checkpointer=None,
    max_turns=DEFAULT_MAX_TURNS,
    context_extractor=None,
    summarizer=None,
    turn_source=None,
    intent_router=None,
    router=None,
    small_talk=None,
    application_agent=None,
    application_tools_factory=None,
):
    """Build the Orchestrator graph around the agents (real ones, or fakes in tests).

    Without a router every valid message goes to the Knowledge Agent. With a
    checkpointer the graph remembers each conversation (thread_id), and a remember
    node keeps that memory to the last max_turns answered turns. With a context
    extractor too, a context node first updates the conversation context for the
    Knowledge Agent. With a summarizer too, older turns are folded into a summary
    instead of dropped; a turn source lets it read them from PostgreSQL. With an
    intent router, an intent node answers chat and unclear messages before the router.
    With an application agent, its tools factory, a router and a checkpointer, the
    router can also send a citizen to the Application Agent; otherwise application
    requests go to the Knowledge Agent.
    """

    builder = StateGraph(AgentState)

    # Only a remembering graph trims its chat; without memory nothing is kept anyway

    last_node = END
    if checkpointer is not None:
        pending_turns = SUMMARY_PENDING_TURNS if summarizer is not None else 0
        builder.add_node(REMEMBER_NODE, RememberNode(max_turns, pending_turns))
        builder.add_edge(REMEMBER_NODE, END)
        last_node = REMEMBER_NODE

    # Older turns are summarized after the answer, before the remember node trims memory

    if checkpointer is not None and summarizer is not None:
        builder.add_node(
            SUMMARIZE_NODE, SummarizeNode(summarizer, max_turns, turn_source)
        )
        builder.add_edge(SUMMARIZE_NODE, last_node)
        last_node = SUMMARIZE_NODE

    # All reply routes pass validation before summaries or checkpoints can save them.

    builder.add_node(RESPONSE_VALIDATION_NODE, ResponseValidationNode())
    builder.add_edge(RESPONSE_VALIDATION_NODE, last_node)
    last_node = RESPONSE_VALIDATION_NODE

    # The agents, each ending the turn; agent_entries maps a route to the first node of its path

    knowledge_node = KnowledgeAgentNode(
        KNOWLEDGE_AGENT_NODE,
        knowledge_agent,
        "knowledge_answer",
        KNOWLEDGE_UNAVAILABLE_ERRORS,
        intent=INTENT_SERVICE_REQUEST,
    )
    builder.add_node(
        KNOWLEDGE_AGENT_NODE,
        RunnableLambda(knowledge_node, afunc=knowledge_node.aexecute),
    )
    builder.add_edge(KNOWLEDGE_AGENT_NODE, last_node)
    knowledge_entry = KNOWLEDGE_AGENT_NODE

    # Context only helps a remembered conversation, so a graph without memory makes no extra LLM
    # call

    if checkpointer is not None and context_extractor is not None:
        builder.add_node(CONTEXT_UPDATE_NODE, ContextUpdateNode(context_extractor))
        builder.add_edge(CONTEXT_UPDATE_NODE, KNOWLEDGE_AGENT_NODE)
        knowledge_entry = CONTEXT_UPDATE_NODE

    agent_entries = {ROUTE_KNOWLEDGE: knowledge_entry}
    if small_talk is not None:
        builder.add_node(
            SMALL_TALK_NODE, AgentNode(SMALL_TALK_NODE, small_talk, intent=INTENT_CHAT)
        )
        builder.add_edge(SMALL_TALK_NODE, last_node)
        agent_entries[ROUTE_SMALL_TALK] = SMALL_TALK_NODE

    # Applications span turns and require memory plus routing. Without either,
    # application requests retain the existing Knowledge Agent fallback.

    if (
        application_agent is not None
        and application_tools_factory is not None
        and checkpointer is not None
        and router is not None
    ):
        builder.add_node(
            APPLICATION_AGENT_NODE,
            ApplicationAgentNode(application_agent, application_tools_factory),
        )
        builder.add_edge(APPLICATION_AGENT_NODE, last_node)
        agent_entries[ROUTE_APPLICATION] = APPLICATION_AGENT_NODE
        router = router.with_routes({ROUTE_APPLICATION: APPLICATION_ROUTE_DESCRIPTION})

    # Without a router every valid message goes to the Knowledge Agent

    service_start = knowledge_entry
    if router is not None:
        check_routes(router, agent_entries)
        builder.add_node(ROUTER_NODE, RouterNode(router))
        builder.add_conditional_edges(ROUTER_NODE, chosen_route, agent_entries)
        service_start = ROUTER_NODE

    # The intent node answers chat and clarify itself, so they skip the router, the search and the
    # answer call

    first_node = service_start
    if intent_router is not None:
        builder.add_node(INTENT_NODE, IntentNode(intent_router))
        builder.add_conditional_edges(
            INTENT_NODE,
            next_after_intent,
            {
                INTENT_CHAT: last_node,
                INTENT_CLARIFY: last_node,
                INTENT_SERVICE_REQUEST: service_start,
            },
        )
        first_node = INTENT_NODE

    # Every message is checked first; an invalid one ends the turn with advice on how to ask

    builder.add_node(INPUT_VALIDATION_NODE, InputValidationNode())
    builder.add_edge(START, INPUT_VALIDATION_NODE)
    builder.add_node(INPUT_SAFETY_NODE, InputSafetyNode())
    builder.add_conditional_edges(
        INPUT_VALIDATION_NODE, has_failed, {True: last_node, False: INPUT_SAFETY_NODE}
    )
    builder.add_conditional_edges(
        INPUT_SAFETY_NODE, has_failed, {True: last_node, False: first_node}
    )

    graph = builder.compile(checkpointer=checkpointer)

    return graph


def create_agents():
    """The real Knowledge Agent, router and small-talk responder from .env.

    The router and small talk share one LLM client; the Knowledge Agent has its own,
    with a fixed low temperature.
    """

    provider = load_llm_provider()

    agents = {
        "knowledge_agent": create_knowledge_agent(),
        "router": Router(provider, ROUTE_DESCRIPTIONS),
        "small_talk": SmallTalkResponder(provider),
    }

    return agents


def create_graph():
    """Build the graph with the real agents from .env, without memory."""

    graph = build_graph(**create_agents())

    return graph


# Helper functions


def chosen_route(state):

    # The route the router node stored for this turn

    route = state["route"]

    return route


def next_after_intent(state):

    # Chat and clarify were answered by the intent node; anything else goes on to the router or the
    # agent

    intent = state.get("intent")
    if intent in (INTENT_CHAT, INTENT_CLARIFY):
        return intent

    return INTENT_SERVICE_REQUEST


def check_routes(router, agent_entries):

    # A route without an agent would end the run with an error, so it stops startup instead

    for route in router.routes:
        if route not in agent_entries:
            raise ValueError(f"No agent for route {route}")
