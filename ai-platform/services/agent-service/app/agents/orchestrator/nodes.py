"""Orchestrator nodes every turn shares: input validation, the agent calls, and remembering."""

import logging

from langchain_core.messages import AIMessage, HumanMessage, RemoveMessage
from langgraph.config import get_stream_writer

from app.agents.orchestrator.constants import (
    ASSISTANT_UNAVAILABLE_REPLY,
    FAILURE_INVALID_QUESTION,
    FAILURE_SAFETY_RESTRICTION,
    FAILURE_UNAVAILABLE,
    INVALID_QUESTION_REPLY,
)
from app.agents.validation import (
    EMPTY_QUESTION_REPLY,
    InvalidQuestionError,
    clean_question,
)
from app.context.models import load_context
from app.deadline import deadline_from
from app.llm.exceptions import LLMError, UnsafeOutputError
from app.llm.safety import (
    checked_output,
    output_safety_reply,
    safety_reply,
    suspicious_text,
)
from app.memory.window import earlier_messages, messages_to_forget
from app.tools.knowledge_rag_client import KnowledgeServiceRequestError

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

        update = {
            "reply": None,
            "route": None,
            "intent": None,
            "knowledge_answer": None,
            "failure": None,
        }

        return update


class InputSafetyNode:
    """Screen citizen input before any router, rewrite or agent model call."""

    def __call__(self, state):
        question = clean_question(latest_question(state["messages"]))
        if suspicious_text(question, allow_explanation=True):
            return reply_without_answer(
                safety_reply(question), FAILURE_SAFETY_RESTRICTION
            )
        return {"failure": None}


class ResponseValidationNode:
    """Validate replies from all routes, including parsed JSON and test adapters."""

    def __call__(self, state):
        if state.get("failure"):
            return {}
        reply = state.get("reply")
        try:
            checked_output(reply.content if reply else None)
        except UnsafeOutputError:
            return reply_without_answer(
                output_safety_reply(latest_question(state["messages"])),
                FAILURE_SAFETY_RESTRICTION,
            )
        return {}


class AgentNode:
    """Graph node that passes the latest question, and the conversation before it, to one agent.

    The agent has answer(question, request_id=None, history=(), **options) and returns a
    model with an answer field. result_key names the state field that keeps the full
    answer; unavailable_errors are the errors that mean the agent cannot answer now;
    intent is the label the turn gets, which decides how the answer is shown.
    """

    def __init__(
        self, name, agent, result_key=None, unavailable_errors=(LLMError,), intent=None
    ):

        self.name = name
        self.agent = agent
        self.result_key = result_key
        self.unavailable_errors = unavailable_errors
        self.intent = intent

    def __call__(self, state, config):

        request_id = read_request_id(config)

        try:
            # Answer the latest question; earlier messages explain follow-ups

            question = latest_question(state["messages"])
            history = earlier_messages(state["messages"])
            options = self.agent_options(state, config)
            answer = self.agent.answer(
                question, request_id=request_id, history=history, **options
            )

        except (InvalidQuestionError, *self.unavailable_errors) as error:
            update = self.failure_update(error, request_id)
            return update

        update = self.answer_update(answer)

        return update

    # Helper methods

    def agent_options(self, state, config):

        # Extra arguments for agents that take more than a question and the chat; none by default

        return {}

    def failure_update(self, error, request_id):

        if isinstance(error, UnsafeOutputError):
            return reply_without_answer(
                output_safety_reply(""), FAILURE_SAFETY_RESTRICTION
            )

        if isinstance(error, InvalidQuestionError):
            # Empty or too long: tell the citizen how to ask instead

            update = reply_without_answer(str(error), FAILURE_INVALID_QUESTION)
            return update

        # Never show internal errors to the citizen; log the type for support

        logger.warning(
            "agent failed",
            extra={
                "request_id": request_id,
                "agent": self.name,
                "error_type": type(error).__name__,
            },
        )
        update = reply_without_answer(ASSISTANT_UNAVAILABLE_REPLY, FAILURE_UNAVAILABLE)

        return update

    def answer_update(self, answer):

        # Add the reply to the chat and keep the full answer for the caller

        reply = AIMessage(content=answer.answer)
        update = {"messages": [reply], "reply": reply, "failure": None}
        if self.result_key is not None:
            update[self.result_key] = answer.model_dump()
        if self.intent is not None:
            update["intent"] = self.intent

        return update


class KnowledgeAgentNode(AgentNode):
    """The Knowledge Agent's node: it also gets the context, the search query, the deadline and the
    stream.
    """

    def agent_options(self, state, config):

        # A streamed run gets the answer's text as it is written

        options = {
            "context": load_context(state.get("context")),
            "deadline": deadline_from(config),
            "search_query": query_text(state.get("clarified_query")),
        }
        if (config.get("configurable") or {}).get("govai_stream"):
            options["on_text"] = get_stream_writer()

        return options

    def failure_update(self, error, request_id):

        # The search refused the question itself, so trying again would not help; advise rephrasing
        # instead

        if isinstance(error, KnowledgeServiceRequestError):
            update = reply_without_answer(
                INVALID_QUESTION_REPLY, FAILURE_INVALID_QUESTION
            )
            return update

        update = super().failure_update(error, request_id)

        return update

    async def aexecute(self, state, config):
        """The async run of the same node, used when the graph is streamed."""

        request_id = read_request_id(config)

        try:
            options = {
                "context": load_context(state.get("context")),
                "search_query": query_text(state.get("clarified_query")),
            }
            if (config.get("configurable") or {}).get("govai_stream"):
                options["on_text"] = get_stream_writer()
            answer = await self.agent.aanswer(
                latest_question(state["messages"]),
                request_id=request_id,
                history=earlier_messages(state["messages"]),
                **options,
            )

        except (InvalidQuestionError, *self.unavailable_errors) as error:
            update = self.failure_update(error, request_id)
            return update

        update = self.answer_update(answer)

        return update


class RememberNode:
    """Graph node that trims the remembered chat and clears per-run fields before it is saved."""

    def __init__(self, max_turns, pending_turns=0):

        self.max_turns = max_turns
        self.pending_turns = pending_turns

    def __call__(self, state):

        # Forget failed and repeated turns, and the oldest beyond the limit; PostgreSQL keeps them
        # until the summary covers them

        forget = messages_to_forget(
            state["messages"],
            self.max_turns,
            answered=state.get("failure") is None,
            pending_turns=self.pending_turns,
        )

        removals = []
        for message in forget:
            removals.append(RemoveMessage(id=message.id))

        # The checkpoint is saved once, after this node, so per-run fields never carry over or sit
        # unencrypted

        update = {
            "messages": removals,
            "clarified_query": None,
            "retrieved_memories": [],
        }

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


def previous_question_of(messages):
    """The citizen's message before the newest one; None in a new conversation."""

    for message in reversed(earlier_messages(messages)):
        if isinstance(message, HumanMessage):
            question = str(message.text)
            return question

    return None


def previous_reply_of(messages):
    """The assistant's last reply before the newest message; None in a new conversation."""

    for message in reversed(earlier_messages(messages)):
        if isinstance(message, AIMessage):
            reply = str(message.text)
            return reply

    return None


def query_message(query):
    """The search query as a message, so memory never holds it as plain text; None when there is
    none.
    """

    message = HumanMessage(content=query) if query else None

    return message


def query_text(message):
    """The query's text, or None when there is none."""

    text = str(message.text) if message is not None else None

    return text


def has_failed(state):
    """True when the turn already has its reply because it failed."""

    failed = state.get("failure") is not None

    return failed


def pending_fields_of(state):
    """The field names an application in progress waits for; [] when there is none."""

    # Names only; the flow never holds values
    flow = state.get("application") or {}
    pending = list(flow.get("pending_fields") or [])

    return pending


def application_stage_of(state):
    """The stage of the application in progress; None when there is none."""

    # A flow saved before stages existed waits for field answers
    flow = state.get("application") or {}
    if not flow:
        return None

    stage = flow.get("stage") or "fields"

    return stage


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
