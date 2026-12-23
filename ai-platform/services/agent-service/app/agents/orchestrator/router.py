"""The router: picks which agent replies to the latest citizen message."""

import logging
import re

from langchain_core.messages import HumanMessage, SystemMessage

from app.agents.application_agent.choices import is_upload_done
from app.agents.orchestrator.constants import ROUTE_APPLICATION, ROUTE_KNOWLEDGE
from app.agents.orchestrator.nodes import (
    application_stage_of,
    latest_question,
    pending_fields_of,
    read_request_id,
)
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

# What each application stage waits for, shown to the router as fixed text, never values
STAGE_WAITING = {
    "consent": "yes or no to using saved details",
    "choice": "upload or type",
    "upload": "done after uploading and confirming a document",
    "review": "confirm the filled application, a detail to change, or cancel",
}


# Router


class Router:
    """Asks the LLM for a route; any failure or unknown reply falls back to the knowledge route."""

    def __init__(self, provider, routes, default_route=ROUTE_KNOWLEDGE):

        self.provider = provider
        self.routes = routes
        self.default_route = default_route

    def route(self, question, request_id=None, history=(), pending_fields=None, stage=None):
        """Choose a route, keeping the application stage and pending field names as context."""

        # The web app's upload notice always goes to the Application Agent, without a model call
        if is_upload_done(question) and ROUTE_APPLICATION in self.routes:
            logger.info("message routed", extra={"request_id": request_id, "route": ROUTE_APPLICATION})
            return ROUTE_APPLICATION

        messages = build_router_messages(question, history, self.routes, pending_fields, stage)

        # While an application waits for an answer, an unclear reply continues it
        fallback = self.fallback_route(pending_fields, stage)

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
            return fallback

        route = self.read_route(reply, fallback)
        logger.info("message routed", extra={"request_id": request_id, "route": route})

        return route

    def with_routes(self, routes):
        """A copy of this router that can also choose the given routes."""

        merged = dict(self.routes)
        merged.update(routes)
        router = Router(self.provider, merged, self.default_route)

        return router

    # Helper methods

    def fallback_route(self, pending_fields, stage=None):

        # An application in progress is continued when routing fails
        if (pending_fields or stage) and ROUTE_APPLICATION in self.routes:
            return ROUTE_APPLICATION

        return self.default_route

    def read_route(self, reply, fallback=None):

        # Normalize a route label such as "SMALL-TALK". Unknown labels use the
        # fallback appropriate for the current application state.

        word = "_".join(re.findall(r"[a-z]+", reply.lower()))
        default = fallback if fallback is not None else self.default_route
        route = word if word in self.routes else default

        return route


class RouterNode:
    """Graph node that stores the router's choice in the state."""

    def __init__(self, router):

        self.router = router

    def __call__(self, state, config):

        # The router sees the latest question and a little of the chat before it

        question = latest_question(state["messages"])
        history = earlier_messages(state["messages"])

        # Pending field names keep short application answers on the application
        # route without adding private field values to routing metadata.

        options = {}
        pending = pending_fields_of(state)
        if pending:
            options["pending_fields"] = pending
        stage = application_stage_of(state)
        if stage:
            options["stage"] = stage
        route = self.router.route(
            question, request_id=read_request_id(config), history=history, **options
        )

        update = {"route": route}

        return update


# Public functions


def build_router_messages(question, history, routes, pending_fields=None, stage=None):
    """Build trusted router instructions and an untrusted chat transcript."""

    # The chat goes in as a transcript, so the model classifies it instead of replying to it

    transcript = history_transcript(
        history, ROUTER_HISTORY_MESSAGES, ROUTER_HISTORY_CHARS
    )
    text = f"Conversation so far:\n{transcript}\n\nLatest message:\n{question}"

    # Only fixed stage text or field names, so the router knows a reply is expected without seeing any value
    if pending_fields or stage:
        stage = stage or "fields"
        waiting = ", ".join(pending_fields) if stage == "fields" and pending_fields else STAGE_WAITING.get(stage, "a reply")
        text = f"Application in progress (stage: {stage}), waiting for: {waiting}\n\n{text}"

    messages = [
        SystemMessage(content=build_router_prompt(routes)),
        HumanMessage(content=text),
    ]

    return messages
