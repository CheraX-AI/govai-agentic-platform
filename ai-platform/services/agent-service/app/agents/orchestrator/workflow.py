"""The Orchestrator graph: START -> input_validation -> router -> agent -> [remember] -> END."""

from langgraph.graph import END, START, StateGraph

from app.agents.knowledge_agent.agent import create_knowledge_agent
from app.agents.orchestrator.constants import (
    INPUT_VALIDATION_NODE,
    KNOWLEDGE_AGENT_NODE,
    REMEMBER_NODE,
    ROUTE_KNOWLEDGE,
    ROUTE_SMALL_TALK,
    ROUTER_NODE,
    SMALL_TALK_NODE,
)
from app.agents.orchestrator.nodes import AgentNode, InputValidationNode, RememberNode, has_failed
from app.agents.orchestrator.prompts import ROUTE_DESCRIPTIONS
from app.agents.orchestrator.router import Router, RouterNode
from app.agents.orchestrator.small_talk import SmallTalkResponder
from app.agents.orchestrator.state import AgentState
from app.llm.exceptions import LLMError
from app.llm.provider import load_llm_provider
from app.memory.config import DEFAULT_MAX_TURNS
from app.tools.knowledge_rag_client import KnowledgeServiceError

# Errors that mean the Knowledge Agent cannot answer right now
KNOWLEDGE_UNAVAILABLE_ERRORS = (KnowledgeServiceError, LLMError)


# Public functions

def build_graph(knowledge_agent, checkpointer=None, max_turns=DEFAULT_MAX_TURNS, router=None, small_talk=None):
    """Build the Orchestrator graph around the agents (real ones, or fakes in tests).

    Without a router every valid message goes to the Knowledge Agent. With a
    checkpointer the graph remembers each conversation (thread_id), and a remember
    node keeps that memory to the last max_turns answered turns.
    """

    builder = StateGraph(AgentState)

    # Only a remembering graph trims its chat; without memory nothing is kept anyway
    last_node = END
    if checkpointer is not None:
        builder.add_node(REMEMBER_NODE, RememberNode(max_turns))
        builder.add_edge(REMEMBER_NODE, END)
        last_node = REMEMBER_NODE

    # The agents, by route; each one ends the turn
    agent_nodes = {ROUTE_KNOWLEDGE: KNOWLEDGE_AGENT_NODE}
    builder.add_node(
        KNOWLEDGE_AGENT_NODE,
        AgentNode(KNOWLEDGE_AGENT_NODE, knowledge_agent, "knowledge_answer", KNOWLEDGE_UNAVAILABLE_ERRORS),
    )
    if small_talk is not None:
        builder.add_node(SMALL_TALK_NODE, AgentNode(SMALL_TALK_NODE, small_talk))
        agent_nodes[ROUTE_SMALL_TALK] = SMALL_TALK_NODE

    for node in agent_nodes.values():
        builder.add_edge(node, last_node)

    # Without a router every valid message goes to the Knowledge Agent
    first_node = KNOWLEDGE_AGENT_NODE
    if router is not None:
        check_routes(router, agent_nodes)
        builder.add_node(ROUTER_NODE, RouterNode(router))
        builder.add_conditional_edges(ROUTER_NODE, chosen_route, agent_nodes)
        first_node = ROUTER_NODE

    # Every message is checked first; an invalid one ends the turn with advice on how to ask
    builder.add_node(INPUT_VALIDATION_NODE, InputValidationNode())
    builder.add_edge(START, INPUT_VALIDATION_NODE)
    builder.add_conditional_edges(INPUT_VALIDATION_NODE, has_failed, {True: last_node, False: first_node})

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


def check_routes(router, agent_nodes):

    # A route without an agent would end the run with an error, so it stops startup instead
    for route in router.routes:
        if route not in agent_nodes:
            raise ValueError(f"No agent for route {route}")
