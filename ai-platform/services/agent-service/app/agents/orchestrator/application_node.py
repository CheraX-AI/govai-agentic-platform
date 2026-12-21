"""The Application Agent's graph node: runs one application turn with tools opened from the run's citizen ticket."""

import logging

from langchain_core.messages import AIMessage
from pydantic import ValidationError

from app.agents.application_agent.ports import ToolError, ToolRejectedError
from app.agents.application_agent.replies import (
    MODEL_DOWN_REPLY,
    SERVICE_DOWN_REPLY,
    SERVICE_REFUSED_REPLY,
    START_FAILED_REPLY,
)
from app.agents.application_agent.schemas import ApplicationFlow
from app.agents.orchestrator.constants import (
    APPLICATION_AGENT_NODE,
    ASSISTANT_UNAVAILABLE_REPLY,
    CITIZEN_TICKET_KEY,
    FAILURE_APPLICATION,
    FAILURE_INVALID_QUESTION,
    FAILURE_UNAVAILABLE,
)
from app.agents.orchestrator.nodes import (
    latest_question,
    read_request_id,
    reply_without_answer,
)
from app.agents.validation import InvalidQuestionError, clean_question
from app.deadline import deadline_from
from app.intent.models import INTENT_SERVICE_REQUEST
from app.llm.exceptions import LLMError

logger = logging.getLogger(__name__)

# Errors that mean the Application Agent cannot answer right now
APPLICATION_UNAVAILABLE_ERRORS = (ToolError, LLMError)


# Nodes

class ApplicationAgentNode:
    """Graph node for the Application Agent; tools_factory(ticket) returns the citizen's ApplicationTools for this run."""

    def __init__(self, agent, tools_factory):

        self.agent = agent
        self.tools_factory = tools_factory

    def __call__(self, state, config):

        request_id = read_request_id(config)

        # The ticket comes from the run config only; it is never logged
        ticket = (config.get("configurable") or {}).get(CITIZEN_TICKET_KEY)
        if not ticket:
            logger.warning("application ticket missing", extra={"request_id": request_id})
            update = reply_without_answer(ASSISTANT_UNAVAILABLE_REPLY, FAILURE_UNAVAILABLE)
            return update

        flow = load_flow(state.get("application"), request_id)

        try:
            # The latest citizen message
            message = clean_question(latest_question(state["messages"]))

            # Tools bound to this citizen's ticket
            tools = self.tools_factory(ticket)

            # Run one application turn
            turn = self.agent.handle(message, flow, tools, deadline=deadline_from(config), request_id=request_id)

        except InvalidQuestionError as error:
            update = reply_without_answer(str(error), FAILURE_INVALID_QUESTION)
            return update

        except APPLICATION_UNAVAILABLE_ERRORS as error:
            # The turn is not kept, so the next one continues from the flow of the last answered turn
            logger.warning(
                "agent failed",
                extra={"request_id": request_id, "agent": APPLICATION_AGENT_NODE, "error_type": type(error).__name__},
            )
            update = reply_without_answer(failure_reply(error, flow), FAILURE_APPLICATION)
            return update

        update = turn_update(turn)

        return update


# Helper functions

def load_flow(data, request_id):

    if not data:
        return None

    try:
        # The flow kept in state from the earlier turn
        flow = ApplicationFlow.model_validate(data)

    except ValidationError:
        logger.warning("application flow unreadable", extra={"request_id": request_id})
        return None

    return flow


def failure_reply(error, flow):

    # Say what failed and whether the application is kept; never the error's text
    if flow is None:
        return START_FAILED_REPLY
    if isinstance(error, LLMError):
        return MODEL_DOWN_REPLY
    if isinstance(error, ToolRejectedError):
        return SERVICE_REFUSED_REPLY

    return SERVICE_DOWN_REPLY


def turn_update(turn):

    # An answered turn, so memory keeps it; the reply holds labels only
    reply = AIMessage(content=turn.reply)
    flow = turn.flow.model_dump() if turn.flow is not None else None
    card = turn.card.model_dump() if turn.card is not None else None
    update = {
        "messages": [reply],
        "reply": reply,
        "knowledge_answer": None,
        "failure": None,
        "intent": INTENT_SERVICE_REQUEST,
        "application": flow,
        "reply_options": list(turn.options) or None,
        "draft_card": card,
    }

    return update
