"""The agent graph: START -> [intent] -> [context_update] -> knowledge_agent -> [summarize] ->
[remember] -> END; chat and clarify skip to [summarize].
"""

import logging

from langchain_core.messages import AIMessage, HumanMessage, RemoveMessage
from langchain_core.runnables import RunnableLambda
from langgraph.config import get_stream_writer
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
from app.context.summarizer import SUMMARY_TIMEOUT_SECONDS, SummaryError
from app.deadline import deadline_from
from app.graph.constants import (
    ASSISTANT_UNAVAILABLE_REPLY,
    CONTEXT_UPDATE_NODE,
    FAILURE_INVALID_QUESTION,
    FAILURE_SAFETY_RESTRICTION,
    FAILURE_UNAVAILABLE,
    INPUT_SAFETY_NODE,
    INTENT_NODE,
    INVALID_QUESTION_REPLY,
    KNOWLEDGE_AGENT_NODE,
    REMEMBER_NODE,
    RESPONSE_VALIDATION_NODE,
    SUMMARIZE_NODE,
)
from app.intent.models import INTENT_CHAT, INTENT_CLARIFY, INTENT_SERVICE_REQUEST
from app.intent.router import INTENT_TIMEOUT_SECONDS, IntentError, create_intent_router
from app.llm.exceptions import LLMError, UnsafeOutputError
from app.llm.safety import (
    checked_output,
    output_safety_reply,
    safety_reply,
    suspicious_text,
)
from app.memory.config import DEFAULT_MAX_TURNS
from app.memory.errors import MemoryUnavailableError
from app.memory.window import (
    SUMMARY_BATCH_TURNS,
    SUMMARY_PENDING_TURNS,
    earlier_messages,
    messages_through,
    messages_to_forget,
    turn_id_of,
    turns_to_summarize,
    window_turn_ids,
)
from app.tools.knowledge_rag_client import (
    KnowledgeServiceError,
    KnowledgeServiceRequestError,
)

logger = logging.getLogger(__name__)

# The intent call is skipped when the workflow alone would be short of time

INTENT_MIN_REMAINING_SECONDS = 12

# The context call is optional: it gets a few seconds, and is skipped when the answer would be short
# of time

CONTEXT_TIMEOUT_SECONDS = 4
CONTEXT_MIN_REMAINING_SECONDS = 18

# The summary waits for a later turn unless it fits before the reply is due

SAVE_RESERVE_SECONDS = 2

# The summary call needs about 3s (a few thousand input tokens, at most a few hundred output); with
# less it would only time out

SUMMARY_MIN_CALL_SECONDS = 3
SUMMARY_MIN_REMAINING_SECONDS = SAVE_RESERVE_SECONDS + SUMMARY_MIN_CALL_SECONDS


# Models


class AgentState(MessagesState):
    """Conversation state shared by every node; messages holds the chat."""

    context: dict | None

    # This run's intent: chat, clarify or service_request; a fixed label, never the message

    intent: str | None

    # The question rewritten for the search; a message, not a str, so even a failed run's checkpoint
    # stores it encrypted

    clarified_query: HumanMessage | None

    # Earlier facts found for this run; cleared before saving

    retrieved_memories: list[str]

    # The message sent back to the citizen; a message, not a str, so memory stores it encrypted

    reply: AIMessage | None

    # The last answer with its scope and prompt version; None when no answer was made

    knowledge_answer: dict | None

    # Why there is no answer: FAILURE_INVALID_QUESTION, FAILURE_UNAVAILABLE, or None on success

    failure: str | None


# Nodes


class InputSafetyNode:
    """Screen before routing, rewriting, retrieval or generation can call a model."""

    def __call__(self, state):
        try:
            question = clean_question(latest_question(state["messages"]))
        except InvalidQuestionError as error:
            return reply_without_answer(str(error), FAILURE_INVALID_QUESTION)
        if suspicious_text(question, allow_explanation=True):
            return reply_without_answer(safety_reply(question), FAILURE_SAFETY_RESTRICTION)

        # Clear any previous turn's failure before choosing this turn's route.

        return {"failure": None}


class ResponseValidationNode:
    """Check parsed replies too, including intent replies decoded from JSON."""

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


class IntentNode:
    """Graph node that reads the newest message's intent: it answers chat and unclear messages
    itself, and sends service requests on.
    """

    def __init__(self, intent_router):

        self.intent_router = intent_router

    def __call__(self, state, config):

        request_id = (config.get("metadata") or {}).get("request_id")

        # An empty or too long message gets its advice from the Knowledge Agent

        try:
            question = clean_question(latest_question(state["messages"]))
        except InvalidQuestionError:
            return {"intent": INTENT_SERVICE_REQUEST}

        # Too little time left: the workflow answers without this call

        deadline = deadline_from(config)
        if not deadline.allows(INTENT_MIN_REMAINING_SECONDS):
            logger.info("intent skipped, short of time", extra={"request_id": request_id})
            return {"intent": INTENT_SERVICE_REQUEST}

        try:
            with deadline.step("intent"):
                decision = self.intent_router.decide(
                    question,
                    context=state.get("context"),
                    previous_question=previous_question_of(state["messages"]),
                    previous_reply=previous_reply_of(state["messages"]),
                    timeout=INTENT_TIMEOUT_SECONDS,
                )

        except UnsafeOutputError:
            return reply_without_answer(output_safety_reply(question), FAILURE_SAFETY_RESTRICTION)
        except (LLMError, IntentError) as error:

            # The workflow still answers, so a failed intent call never fails the turn

            logger.warning(
                "intent not read",
                extra={"request_id": request_id, "error_type": type(error).__name__},
            )
            return {"intent": INTENT_SERVICE_REQUEST}

        # Only the label is logged, never the message or the reply

        logger.info("intent read", extra={"request_id": request_id, "intent": decision.intent})
        if not decision.replies_directly():
            return {"intent": INTENT_SERVICE_REQUEST}

        # The reply is this turn's answer, so memory keeps it like any answered turn; the context is
        # left as it was

        reply = AIMessage(content=decision.reply)
        update = {
            "messages": [reply],
            "reply": reply,
            "knowledge_answer": None,
            "failure": None,
            "intent": decision.intent,
            "clarified_query": None,
        }

        return update


class ContextUpdateNode:
    """Graph node that updates the conversation context from the newest message before it is
    answered.
    """

    def __init__(self, context_extractor):

        self.context_extractor = context_extractor

    def __call__(self, state, config):

        request_id = (config.get("metadata") or {}).get("request_id")

        # An invalid message gets its advice from the Knowledge Agent; a greeting says nothing about
        # the task

        try:
            question = clean_question(latest_question(state["messages"]))
        except InvalidQuestionError:

            # A query left by an earlier run is never reused

            return {"clarified_query": None}

        if len(question) < MIN_SEARCH_LENGTH:
            return {"clarified_query": None}

        # Too little time left: the question is answered with the context it had

        deadline = deadline_from(config)
        if not deadline.allows(CONTEXT_MIN_REMAINING_SECONDS):
            logger.info(
                "conversation context skipped, short of time", extra={"request_id": request_id}
            )
            return {"clarified_query": None}

        previous = load_context(state.get("context"))
        previous_question = previous_question_of(state["messages"])

        try:
            with deadline.step("context"):
                update = self.context_extractor.extract(
                    previous,
                    question,
                    previous_question=previous_question,
                    timeout=CONTEXT_TIMEOUT_SECONDS,
                )

        except (LLMError, ContextExtractionError) as error:

            # The question is still answered, with the context it had

            logger.warning(
                "conversation context not updated",
                extra={"request_id": request_id, "error_type": type(error).__name__},
            )
            return {"clarified_query": None}

        # The new context, and the search query for this run only

        context = apply_update(previous, update)
        result = {
            "context": context.model_dump(),
            "clarified_query": query_message(update.search_query),
        }

        return result


class KnowledgeAgentNode:
    """Graph node that passes the latest question, and the conversation before it, to the
    Knowledge Agent.
    """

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
            search_query = query_text(state.get("clarified_query"))

            # A streamed run gets the answer's text as it is written

            options = {}
            if (config.get("configurable") or {}).get("govai_stream"):
                options["on_text"] = get_stream_writer()

            answer = self.knowledge_agent.answer(
                question,
                request_id=request_id,
                history=history,
                context=context,
                deadline=deadline_from(config),
                search_query=search_query,
                **options,
            )

        except InvalidQuestionError as error:

            # Empty or too long: tell the citizen how to ask instead

            update = reply_without_answer(str(error), FAILURE_INVALID_QUESTION)
            return update

        except KnowledgeServiceRequestError:

            # The search refused the question itself, so trying again would not help; advise
            # rephrasing instead

            update = reply_without_answer(INVALID_QUESTION_REPLY, FAILURE_INVALID_QUESTION)
            return update

        except UnsafeOutputError:
            return reply_without_answer(
                output_safety_reply(latest_question(state["messages"])),
                FAILURE_SAFETY_RESTRICTION,
            )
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

    async def aexecute(self, state, config):
        request_id = (config.get("metadata") or {}).get("request_id")
        try:
            answer = await self.knowledge_agent.aanswer(
                latest_question(state["messages"]),
                request_id=request_id,
                history=earlier_messages(state["messages"]),
                on_text=get_stream_writer()
                if (config.get("configurable") or {}).get("govai_stream")
                else None,
            )
        except InvalidQuestionError as error:
            return reply_without_answer(str(error), FAILURE_INVALID_QUESTION)
        except UnsafeOutputError:
            return reply_without_answer(
                output_safety_reply(latest_question(state["messages"])),
                FAILURE_SAFETY_RESTRICTION,
            )
        except (KnowledgeServiceError, LLMError) as error:
            logger.warning(
                "knowledge agent failed",
                extra={"request_id": request_id, "error_type": type(error).__name__},
            )
            return reply_without_answer(ASSISTANT_UNAVAILABLE_REPLY, FAILURE_UNAVAILABLE)
        reply = AIMessage(content=answer.answer)
        return {
            "messages": [reply],
            "reply": reply,
            "knowledge_answer": answer.model_dump(),
            "failure": None,
        }


class SummarizeNode:
    """Graph node that folds the oldest unsummarized turns into the conversation summary, a batch
    at a time.
    """

    def __init__(self, summarizer, max_turns, turn_source=None):

        self.summarizer = summarizer
        self.max_turns = max_turns
        self.turn_source = turn_source

    def __call__(self, state, config):

        request_id = (config.get("metadata") or {}).get("request_id")

        # Only an answered run changes memory; a failed one is forgotten by the remember node

        if state.get("failure") is not None:
            return {}

        # Nothing to do until a whole batch is beyond the window

        if not turns_to_summarize(state["messages"], self.max_turns):
            return {}

        # Too little time left for the call and the save: a later turn summarizes them

        deadline = deadline_from(config)
        if not deadline.allows(SUMMARY_MIN_REMAINING_SECONDS):
            logger.info(
                "conversation summary postponed, short of time", extra={"request_id": request_id}
            )
            return {}

        previous = load_context(state.get("context"))

        try:

            # The oldest turns the summary does not cover yet

            batch = self.read_batch(state, config, previous)

        except MemoryUnavailableError as error:

            # The summary waits; the turns stay in PostgreSQL

            logger.warning(
                "conversation summary postponed, turns unavailable",
                extra={"request_id": request_id, "error_type": type(error).__name__},
            )
            return {}

        if not batch:
            return {}

        # The call gets the time left minus the save reserve, at most its own limit

        timeout = deadline.timeout(SUMMARY_TIMEOUT_SECONDS, SAVE_RESERVE_SECONDS)
        if timeout < SUMMARY_MIN_CALL_SECONDS:
            logger.info(
                "conversation summary postponed, short of time", extra={"request_id": request_id}
            )
            return {}

        try:
            with deadline.step("summary"):
                summary = self.summarizer.summarize(
                    previous.conversation_summary, batch, timeout=timeout
                )

        except (LLMError, SummaryError) as error:

            # The previous summary and cursor are kept, so the next answered turn retries the same
            # batch

            logger.warning(
                "conversation summary not updated",
                extra={"request_id": request_id, "error_type": type(error).__name__},
            )
            return {}

        # The new summary and the removal of the turns it covers are one update, so no turn is
        # summarized twice

        through_turn_id = turn_id_of(batch[-1])
        context = with_summary(previous, summary, through_turn_id)
        removals = []
        for message in messages_through(state["messages"], through_turn_id):
            removals.append(RemoveMessage(id=message.id))

        update = {"context": context.model_dump(), "messages": removals}

        return update

    # Helper methods

    def read_batch(self, state, config, previous):

        # Without PostgreSQL (LangGraph Studio, tests) the batch is the oldest turns memory holds

        if self.turn_source is None:
            batch = turns_to_summarize(state["messages"], self.max_turns)
            return batch

        # PostgreSQL holds every answered turn, so turns memory already trimmed are summarized too

        conversation_id = (config.get("configurable") or {}).get("thread_id")
        batch = self.turn_source.unsummarized_turns(
            conversation_id,
            previous.summarized_through_turn_id,
            SUMMARY_BATCH_TURNS,
        )

        # Never summarize a turn the window still shows the model

        window = window_turn_ids(state["messages"], self.max_turns)
        for turn in batch:
            if turn_id_of(turn) in window:
                return []

        return batch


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

        update = {"messages": removals, "clarified_query": None, "retrieved_memories": []}

        return update


# Public functions


def build_graph(
    knowledge_agent,
    checkpointer=None,
    max_turns=DEFAULT_MAX_TURNS,
    context_extractor=None,
    summarizer=None,
    turn_source=None,
    intent_router=None,
):
    """Build the graph around a Knowledge Agent (real, or a fake in tests).

    With a checkpointer the graph remembers each conversation (thread_id), and a remember node
    keeps that memory to the last max_turns answered turns. With a context extractor too, a
    context node first updates the conversation context. With a summarizer too, older turns
    are folded into a summary instead of dropped. With a turn source too, the summary reads
    its turns from PostgreSQL, so trimmed turns are still summarized. With an intent router,
    an intent node answers chat and unclear messages first; service requests go on unchanged.
    """

    # Create the graph with the shared conversation state

    builder = StateGraph(AgentState)

    # Every service request, and every message when there is no intent node, goes to the Knowledge
    # Agent

    node = KnowledgeAgentNode(knowledge_agent)
    builder.add_node(KNOWLEDGE_AGENT_NODE, RunnableLambda(node, afunc=node.aexecute))
    workflow_start = KNOWLEDGE_AGENT_NODE

    # Context only helps a remembered conversation, so a graph without memory makes no extra LLM
    # call

    if checkpointer is not None and context_extractor is not None:
        builder.add_node(CONTEXT_UPDATE_NODE, ContextUpdateNode(context_extractor))
        builder.add_edge(CONTEXT_UPDATE_NODE, KNOWLEDGE_AGENT_NODE)
        workflow_start = CONTEXT_UPDATE_NODE

    # Only a remembering graph trims its chat; without memory nothing is kept anyway

    last_node = END
    if checkpointer is not None:
        pending_turns = SUMMARY_PENDING_TURNS if summarizer is not None else 0
        builder.add_node(REMEMBER_NODE, RememberNode(max_turns, pending_turns))
        builder.add_edge(REMEMBER_NODE, END)
        last_node = REMEMBER_NODE

    # Older turns are summarized after the answer, before the remember node trims memory

    if checkpointer is not None and summarizer is not None:
        builder.add_node(SUMMARIZE_NODE, SummarizeNode(summarizer, max_turns, turn_source))
        builder.add_edge(SUMMARIZE_NODE, last_node)
        last_node = SUMMARIZE_NODE

    # Validate completed replies before summarization or successful persistence.

    builder.add_node(RESPONSE_VALIDATION_NODE, ResponseValidationNode())
    builder.add_edge(RESPONSE_VALIDATION_NODE, last_node)
    builder.add_edge(KNOWLEDGE_AGENT_NODE, RESPONSE_VALIDATION_NODE)

    # The intent node answers chat and clarify itself, so they skip the context, the search and the
    # answer call

    if intent_router is not None:
        builder.add_node(INTENT_NODE, IntentNode(intent_router))
        first_node = INTENT_NODE
        builder.add_conditional_edges(
            INTENT_NODE,
            next_after_intent,
            {
                INTENT_CHAT: RESPONSE_VALIDATION_NODE,
                INTENT_CLARIFY: RESPONSE_VALIDATION_NODE,
                INTENT_SERVICE_REQUEST: workflow_start,
            },
        )
    else:
        first_node = workflow_start

    # A rejected question bypasses every AI call, including the intent router.
    # The normal ending still performs the existing failed-turn memory cleanup.

    builder.add_node(INPUT_SAFETY_NODE, InputSafetyNode())
    builder.add_edge(START, INPUT_SAFETY_NODE)
    builder.add_conditional_edges(
        INPUT_SAFETY_NODE,
        next_after_safety,
        {"blocked": last_node, "continue": first_node},
    )

    graph = builder.compile(checkpointer=checkpointer)

    return graph


def create_graph():
    """Build the graph with the real Knowledge Agent and intent router from .env, without memory."""

    knowledge_agent = create_knowledge_agent()
    graph = build_graph(knowledge_agent, intent_router=create_intent_router())

    return graph


# Helper functions


def latest_question(messages):

    # Walk back to the newest message from the citizen

    for message in reversed(messages):
        if isinstance(message, HumanMessage):
            question = str(message.text)
            return question

    raise InvalidQuestionError(EMPTY_QUESTION_REPLY)


def previous_question_of(messages):

    # The citizen's message before the newest one; None in a new conversation

    for message in reversed(earlier_messages(messages)):
        if isinstance(message, HumanMessage):
            question = str(message.text)
            return question

    return None


def previous_reply_of(messages):

    # The assistant's last reply before the newest message; None in a new conversation

    for message in reversed(earlier_messages(messages)):
        if isinstance(message, AIMessage):
            reply = str(message.text)
            return reply

    return None


def next_after_safety(state):
    """Only locally accepted questions continue to the existing AI workflow."""
    if state.get("failure"):
        return "blocked"
    return "continue"


def next_after_intent(state):

    if state.get("failure"):
        return INTENT_CHAT

    # Chat and clarify were answered by the intent node; anything else goes on to the workflow

    intent = state.get("intent")
    if intent in (INTENT_CHAT, INTENT_CLARIFY):
        return intent

    return INTENT_SERVICE_REQUEST


def query_message(query):

    # A message, so memory never holds the query as plain text

    message = HumanMessage(content=query) if query else None

    return message


def query_text(message):

    # The query's text, or None when there is none

    text = str(message.text) if message is not None else None

    return text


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
