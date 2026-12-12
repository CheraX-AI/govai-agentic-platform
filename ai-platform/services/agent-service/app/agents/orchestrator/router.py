"""The router: picks which agent replies to the latest citizen message."""

import logging
import re

from langchain_core.messages import HumanMessage, SystemMessage

from app.agents.orchestrator.constants import ROUTE_KNOWLEDGE
from app.agents.orchestrator.nodes import latest_question, read_request_id
from app.agents.orchestrator.prompts import ROUTER_PROMPT_VERSION, build_router_prompt
from app.llm.exceptions import LLMError
from app.llm.provider import invoke_llm
from app.llm.tracing import build_trace_config
from app.memory.window import earlier_messages, history_transcript

logger = logging.getLogger(__name__)

AGENT_NAME = "router"

# Routing needs only the recent context, so the call stays small and fast

ROUTER_HISTORY_MESSAGES = 6
ROUTER_HISTORY_CHARS = 500


# Router


class Router:
    """Asks the LLM for a route; any failure or unknown reply falls back to the knowledge route."""

    def __init__(self, provider, routes, default_route=ROUTE_KNOWLEDGE):

        self.provider = provider
        self.routes = routes
        self.default_route = default_route

    def route(self, question, request_id=None, history=()):
        """Return one of the route names for the latest question."""

        messages = build_router_messages(question, history, self.routes)

        try:
            # A one-word classification, labelled for LangSmith

            config = build_trace_config(AGENT_NAME, "route", ROUTER_PROMPT_VERSION)
            reply = invoke_llm(self.provider, messages, config=config)

        except LLMError as error:
            # Routing is not worth failing the turn for; the knowledge route is today's behaviour

            logger.warning(
                "router failed",
                extra={"request_id": request_id, "error_type": type(error).__name__},
            )
            return self.default_route

        route = self.read_route(reply)
        logger.info("message routed", extra={"request_id": request_id, "route": route})

        return route

    # Helper methods

    def read_route(self, reply):

        # Join the words, so "Small talk." or "SMALL-TALK" read as small_talk; anything else is the
        # default

        word = "_".join(re.findall(r"[a-z]+", reply.lower()))
        route = word if word in self.routes else self.default_route

        return route


class RouterNode:
    """Graph node that stores the router's choice in the state."""

    def __init__(self, router):

        self.router = router

    def __call__(self, state, config):

        # The router sees the latest question and a little of the chat before it

        question = latest_question(state["messages"])
        history = earlier_messages(state["messages"])
        route = self.router.route(
            question, request_id=read_request_id(config), history=history
        )

        update = {"route": route}

        return update


# Public functions


def build_router_messages(question, history, routes):
    """Build router instructions and a data message containing recent chat."""

    # The chat goes in as a transcript, so the model classifies it instead of replying to it

    transcript = history_transcript(
        history, ROUTER_HISTORY_MESSAGES, ROUTER_HISTORY_CHARS
    )
    text = f"Conversation so far:\n{transcript}\n\nLatest message:\n{question}"

    messages = [
        SystemMessage(content=build_router_prompt(routes)),
        HumanMessage(content=text),
    ]

    return messages
