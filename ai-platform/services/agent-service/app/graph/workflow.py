"""The agent graph: START -> [context_update] -> knowledge_agent -> [summarize] -> [remember] -> END."""

import logging

from langchain_core.messages import AIMessage, HumanMessage, RemoveMessage
from langgraph.graph import END, START, MessagesState, StateGraph

from app.agents.knowledge_agent.agent import create_knowledge_agent
from app.agents.knowledge_agent.validation import (
    EMPTY_QUESTION_REPLY,
    MIN_SEARCH_LENGTH,
    InvalidQuestionError,
    clean_question,
)
from app.context.extractor import ContextExtractionError
from app.context.models import apply_update, load_context, with_summary
from app.context.summarizer import SummaryError
from app.graph.constants import (
    ASSISTANT_UNAVAILABLE_REPLY,
    CONTEXT_UPDATE_NODE,
    FAILURE_INVALID_QUESTION,
    FAILURE_UNAVAILABLE,
    KNOWLEDGE_AGENT_NODE,
    REMEMBER_NODE,
    SUMMARIZE_NODE,
)
from app.llm.exceptions import LLMError
from app.memory.config import DEFAULT_MAX_TURNS
from app.memory.window import (
    SUMMARY_PENDING_TURNS,
    earlier_messages,
    messages_to_forget,
    turn_id_of,
    turns_to_summarize,
)
from app.tools.knowledge_rag_client import KnowledgeServiceError

logger = logging.getLogger(__name__)


# Models

class AgentState(MessagesState):
    """Conversation state shared by every node; messages holds the chat."""
    context: dict | None

    # The question rewritten to stand alone; cleared before saving, as memory would store a str unencrypted
    clarified_query: str | None

    # Earlier facts found for this run; cleared before saving
    retrieved_memories: list[str]

    # The message sent back to the citizen; a message, not a str, so memory stores it encrypted
    reply: AIMessage | None

    # The last answer with its scope and prompt version; None when no answer was made
    knowledge_answer: dict | None

    # Why there is no answer: FAILURE_INVALID_QUESTION, FAILURE_UNAVAILABLE, or None on success
    failure: str | None


# Nodes

class ContextUpdateNode:
    """Graph node that updates the conversation context from the newest message before it is answered."""

    def __init__(self, context_extractor):

        self.context_extractor = context_extractor

    def __call__(self, state, config):

        request_id = (config.get("metadata") or {}).get("request_id")

        # An invalid message gets its advice from the Knowledge Agent; a greeting says nothing about the task
        try:
            question = clean_question(latest_question(state["messages"]))
        except InvalidQuestionError:
            return {}

        if len(question) < MIN_SEARCH_LENGTH:
            return {}

        previous = load_context(state.get("context"))

        try:
            update = self.context_extractor.extract(previous, question)

        except (LLMError, ContextExtractionError) as error:
            # The question is still answered, with the context it had
            logger.warning(
                "conversation context not updated",
                extra={"request_id": request_id, "error_type": type(error).__name__},
            )
            return {}

        context = apply_update(previous, update)
        update = {"context": context.model_dump()}

        return update


class KnowledgeAgentNode:
    """Graph node that passes the latest question, and the conversation before it, to the Knowledge Agent."""

    def __init__(self, knowledge_agent):

        self.knowledge_agent = knowledge_agent

    def __call__(self, state, config):

        # The callers put a request ID in the run metadata
        request_id = (config.get("metadata") or {}).get("request_id")

        try:
            # Answer the latest question; earlier messages and the context explain follow-ups
            question = latest_question(state["messages"])
            history = earlier_messages(state["messages"])
            context = load_context(state.get("context"))
            answer = self.knowledge_agent.answer(question, request_id=request_id, history=history, context=context)

        except InvalidQuestionError as error:
            # Empty or too long: tell the citizen how to ask instead
            update = reply_without_answer(str(error), FAILURE_INVALID_QUESTION)
            return update

        except (KnowledgeServiceError, LLMError) as error:
            # Never show internal errors to the citizen; log the type for support
            logger.warning(
                "knowledge agent failed",
                extra={"request_id": request_id, "error_type": type(error).__name__},
            )
            update = reply_without_answer(ASSISTANT_UNAVAILABLE_REPLY, FAILURE_UNAVAILABLE)
            return update

        # Add the reply to the chat and keep the full answer for the caller
        reply = AIMessage(content=answer.answer)
        update = {
            "messages": [reply],
            "reply": reply,
            "knowledge_answer": answer.model_dump(),
            "failure": None,
        }

        return update


class SummarizeNode:
    """Graph node that folds the oldest turns beyond the window into the conversation summary, a batch at a time."""

    def __init__(self, summarizer, max_turns):

        self.summarizer = summarizer
        self.max_turns = max_turns

    def __call__(self, state, config):

        request_id = (config.get("metadata") or {}).get("request_id")

        # Only an answered run changes memory; a failed one is forgotten by the remember node
        if state.get("failure") is not None:
            return {}

        # Nothing to do until a whole batch is beyond the window
        batch = turns_to_summarize(state["messages"], self.max_turns)
        if not batch:
            return {}

        previous = load_context(state.get("context"))

        try:
            summary = self.summarizer.summarize(previous.conversation_summary, batch)

        except (LLMError, SummaryError) as error:
            # The turns stay in memory, so the next answered turn tries again
            logger.warning(
                "conversation summary not updated",
                extra={"request_id": request_id, "error_type": type(error).__name__},
            )
            return {}

        # The new summary and the removal of its turns are one update, so no turn is ever summarized twice
        context = with_summary(previous, summary, turn_id_of(batch[-1]))
        removals = []
        for turn in batch:
            for message in turn:
                removals.append(RemoveMessage(id=message.id))

        update = {"context": context.model_dump(), "messages": removals}

        return update


class RememberNode:
    """Graph node that trims the remembered chat and clears per-run fields before it is saved."""

    def __init__(self, max_turns, pending_turns=0):

        self.max_turns = max_turns
        self.pending_turns = pending_turns

    def __call__(self, state):

        # Forget failed and repeated turns, and the oldest beyond the limit
        forget = messages_to_forget(
            state["messages"],
            self.max_turns,
            answered=state.get("failure") is None,
            pending_turns=self.pending_turns,
        )

        removals = []
        for message in forget:
            removals.append(RemoveMessage(id=message.id))

        # The checkpoint is saved once, after this node, so per-run fields never carry over or sit unencrypted
        update = {"messages": removals, "clarified_query": None, "retrieved_memories": []}

        return update


# Public functions

def build_graph(knowledge_agent, checkpointer=None, max_turns=DEFAULT_MAX_TURNS, context_extractor=None, summarizer=None):
    """Build the graph around a Knowledge Agent (real, or a fake in tests).

    With a checkpointer the graph remembers each conversation (thread_id), and a
    remember node keeps that memory to the last max_turns answered turns. With a
    context extractor too, a context node first updates the conversation context.
    With a summarizer too, older turns are folded into a summary instead of dropped.
    """

    # Create the graph with the shared conversation state
    builder = StateGraph(AgentState)

    # Every message, greetings included, goes to the Knowledge Agent
    builder.add_node(KNOWLEDGE_AGENT_NODE, KnowledgeAgentNode(knowledge_agent))

    # Context only helps a remembered conversation, so a graph without memory makes no extra LLM call
    if checkpointer is not None and context_extractor is not None:
        builder.add_node(CONTEXT_UPDATE_NODE, ContextUpdateNode(context_extractor))
        builder.add_edge(START, CONTEXT_UPDATE_NODE)
        builder.add_edge(CONTEXT_UPDATE_NODE, KNOWLEDGE_AGENT_NODE)
    else:
        builder.add_edge(START, KNOWLEDGE_AGENT_NODE)

    # Only a remembering graph trims its chat; without memory nothing is kept anyway
    last_node = END
    if checkpointer is not None:
        pending_turns = SUMMARY_PENDING_TURNS if summarizer is not None else 0
        builder.add_node(REMEMBER_NODE, RememberNode(max_turns, pending_turns))
        builder.add_edge(REMEMBER_NODE, END)
        last_node = REMEMBER_NODE

    # Older turns are summarized after the answer, before the remember node trims memory
    if checkpointer is not None and summarizer is not None:
        builder.add_node(SUMMARIZE_NODE, SummarizeNode(summarizer, max_turns))
        builder.add_edge(SUMMARIZE_NODE, last_node)
        last_node = SUMMARIZE_NODE

    builder.add_edge(KNOWLEDGE_AGENT_NODE, last_node)

    graph = builder.compile(checkpointer=checkpointer)

    return graph


def create_graph():
    """Build the graph with the real Knowledge Agent from .env, without memory."""

    knowledge_agent = create_knowledge_agent()
    graph = build_graph(knowledge_agent)

    return graph


# Helper functions

def latest_question(messages):

    # Walk back to the newest message from the citizen
    for message in reversed(messages):
        if isinstance(message, HumanMessage):
            question = str(message.text)
            return question

    raise InvalidQuestionError(EMPTY_QUESTION_REPLY)


def reply_without_answer(reply, failure):

    # A chat reply with no knowledge answer behind it, and the reason why
    message = AIMessage(content=reply)
    update = {
        "messages": [message],
        "reply": message,
        "knowledge_answer": None,
        "failure": failure,
    }

    return update
