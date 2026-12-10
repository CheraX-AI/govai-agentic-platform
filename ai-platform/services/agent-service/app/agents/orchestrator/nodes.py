"""Orchestrator nodes every turn shares: input validation, the agent call, and remembering."""

import logging

from langchain_core.messages import AIMessage, HumanMessage, RemoveMessage

from app.agents.validation import EMPTY_QUESTION_REPLY, InvalidQuestionError, clean_question
from app.agents.orchestrator.constants import ASSISTANT_UNAVAILABLE_REPLY, FAILURE_INVALID_QUESTION, FAILURE_UNAVAILABLE
from app.llm.exceptions import LLMError
from app.memory.window import earlier_messages, messages_to_forget

logger = logging.getLogger(__name__)


# Nodes

class InputValidationNode:
    """Graph node that checks the latest citizen message before any agent sees it."""

    def __call__(self, state):

        try:
            # An empty or too long message never reaches the router or an agent
            clean_question(latest_question(state["messages"]))

        except InvalidQuestionError as error:
            update = reply_without_answer(str(error), FAILURE_INVALID_QUESTION)
            return update

        # Clear the last turn's results, so a remembered conversation never shows them again
        update = {"reply": None, "route": None, "knowledge_answer": None, "failure": None}

        return update


class AgentNode:
    """Graph node that passes the latest question, and the conversation before it, to one agent.

    The agent has answer(question, request_id=None, history=()) and returns a model
    with an answer field. result_key names the state field that keeps the full
    answer; unavailable_errors are the errors that mean the agent cannot answer now.
    """

    def __init__(self, name, agent, result_key=None, unavailable_errors=(LLMError,)):

        self.name = name
        self.agent = agent
        self.result_key = result_key
        self.unavailable_errors = unavailable_errors

    def __call__(self, state, config):

        request_id = read_request_id(config)

        try:
            # Answer the latest question; earlier messages explain follow-ups
            question = latest_question(state["messages"])
            history = earlier_messages(state["messages"])
            answer = self.agent.answer(question, request_id=request_id, history=history)

        except InvalidQuestionError as error:
            # Empty or too long: tell the citizen how to ask instead
            update = reply_without_answer(str(error), FAILURE_INVALID_QUESTION)
            return update

        except self.unavailable_errors as error:
            # Never show internal errors to the citizen; log the type for support
            logger.warning(
                "agent failed",
                extra={"request_id": request_id, "agent": self.name, "error_type": type(error).__name__},
            )
            update = reply_without_answer(ASSISTANT_UNAVAILABLE_REPLY, FAILURE_UNAVAILABLE)
            return update

        # Add the reply to the chat and keep the full answer for the caller
        reply = AIMessage(content=answer.answer)
        update = {"messages": [reply], "reply": reply, "failure": None}
        if self.result_key is not None:
            update[self.result_key] = answer.model_dump()

        return update


class RememberNode:
    """Graph node that trims the remembered chat before it is saved."""

    def __init__(self, max_turns):

        self.max_turns = max_turns

    def __call__(self, state):

        # Forget failed and repeated turns, and the oldest beyond the limit
        forget = messages_to_forget(state["messages"], self.max_turns, answered=state.get("failure") is None)

        removals = []
        for message in forget:
            removals.append(RemoveMessage(id=message.id))

        update = {"messages": removals}

        return update


# Public functions

def latest_question(messages):
    """The text of the newest citizen message; InvalidQuestionError when there is none."""

    # Walk back to the newest message from the citizen
    for message in reversed(messages):
        if isinstance(message, HumanMessage):
            question = str(message.text)
            return question

    raise InvalidQuestionError(EMPTY_QUESTION_REPLY)


def read_request_id(config):
    """The request ID the callers put in the run metadata, or None."""

    request_id = (config.get("metadata") or {}).get("request_id")

    return request_id


def has_failed(state):
    """True when the turn already has its reply because it failed."""

    failed = state.get("failure") is not None

    return failed


# Helper functions

def reply_without_answer(reply, failure):

    # A chat reply with no answer behind it, and the reason why
    message = AIMessage(content=reply)
    update = {
        "messages": [message],
        "reply": message,
        "knowledge_answer": None,
        "failure": failure,
    }

    return update
