"""Orchestrator nodes that use the conversation context: intent, context update, and summarize."""

import logging

from langchain_core.messages import AIMessage, RemoveMessage

from app.agents.application_agent.choices import is_upload_done
from app.agents.orchestrator.constants import FAILURE_SAFETY_RESTRICTION
from app.agents.orchestrator.nodes import (
    latest_question,
    previous_question_of,
    previous_reply_of,
    query_message,
    reply_without_answer,
)
from app.agents.validation import (
    MIN_SEARCH_LENGTH,
    InvalidQuestionError,
    clean_question,
)
from app.context.extractor import ContextExtractionError
from app.context.models import apply_update, load_context, with_summary
from app.context.summarizer import SUMMARY_TIMEOUT_SECONDS, SummaryError
from app.deadline import deadline_from
from app.intent.models import INTENT_SERVICE_REQUEST
from app.intent.router import INTENT_TIMEOUT_SECONDS, IntentError
from app.llm.exceptions import LLMError, UnsafeOutputError
from app.llm.safety import output_safety_reply
from app.memory.errors import MemoryUnavailableError
from app.memory.window import (
    SUMMARY_BATCH_TURNS,
    messages_through,
    turn_id_of,
    turns_to_summarize,
    window_turn_ids,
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


# Nodes


class IntentNode:
    """Graph node that reads the newest message's intent: it answers chat and unclear messages
    itself, and sends service requests on.
    """

    def __init__(self, intent_router):

        self.intent_router = intent_router

    def __call__(self, state, config):

        request_id = (config.get("metadata") or {}).get("request_id")

        # An application in progress goes to the router, so yes, no, done or a phone number stays with it

        if state.get("application"):
            return {"intent": INTENT_SERVICE_REQUEST}

        # The web app's upload notice skips the intent model; the router sends it to the Application Agent
        if is_upload_done(latest_question(state["messages"])):
            return {"intent": INTENT_SERVICE_REQUEST}

        # An empty or too long message gets its advice from the Knowledge Agent

        try:
            question = clean_question(latest_question(state["messages"]))
        except InvalidQuestionError:
            return {"intent": INTENT_SERVICE_REQUEST}

        # Too little time left: the workflow answers without this call

        deadline = deadline_from(config)
        if not deadline.allows(INTENT_MIN_REMAINING_SECONDS):
            logger.info(
                "intent skipped, short of time", extra={"request_id": request_id}
            )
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
            return reply_without_answer(
                output_safety_reply(question), FAILURE_SAFETY_RESTRICTION
            )
        except (LLMError, IntentError) as error:
            # The workflow still answers, so a failed intent call never fails the turn

            logger.warning(
                "intent not read",
                extra={"request_id": request_id, "error_type": type(error).__name__},
            )
            return {"intent": INTENT_SERVICE_REQUEST}

        # Only the label is logged, never the message or the reply

        logger.info(
            "intent read", extra={"request_id": request_id, "intent": decision.intent}
        )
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
                "conversation context skipped, short of time",
                extra={"request_id": request_id},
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
                "conversation summary postponed, short of time",
                extra={"request_id": request_id},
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
                "conversation summary postponed, short of time",
                extra={"request_id": request_id},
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
