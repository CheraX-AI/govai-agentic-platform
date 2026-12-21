"""Citizens' conversations: start and finish turns, keep short-term memory and context in step,
serve and delete history.
"""

import logging

from app.context.models import load_context
from app.conversations.application import record_flow
from app.conversations.models import (
    START_BUSY,
    ConversationBusyError,
    ConversationNotFoundError,
)
from app.conversations.rules import decide_start, title_of
from app.memory.errors import MemoryDataError, MemoryUnavailableError
from app.memory.window import turns_to_messages

logger = logging.getLogger(__name__)

# Checkpoint metadata: the turn a run answered, and the newest answered turn its memory started from

TURN_ID_KEY = "turn_id"
AFTER_TURN_ID_KEY = "after_turn_id"
ATTEMPT_KEY = "attempt"


# Service


class ConversationService:
    """The store holds every turn and is the truth; the checkpointer holds each conversation's
    recent state.

    Both are injected (ConversationStore and a LangGraph checkpointer), so this module imports
    no database code. A checkpoint is used only when it holds exactly the answered turns the
    store has; anything else is deleted and rebuilt from the store.
    """

    def __init__(
        self, store, checkpointer, max_turns, in_flight_seconds, replay_seconds, pending_turns=0
    ):

        self.store = store
        self.checkpointer = checkpointer
        self.max_turns = max_turns

        # Older turns memory may hold while they wait for their summary (0 without a summarizer)

        self.pending_turns = pending_turns
        self.in_flight_seconds = in_flight_seconds
        self.replay_seconds = replay_seconds

    def start(self, subject, conversation_id, question, message_id=None):
        """Save the question as pending (creating the conversation when conversation_id is None
        or, with a message_id, unknown).

        Raises ConversationNotFoundError, ConversationBusyError or MemoryUnavailableError.
        """

        def decide(last, same):
            return decide_start(
                last, question, self.replay_seconds, same, named=message_id is not None
            )

        started = self.store.start_turn(
            subject,
            conversation_id,
            question,
            title_of(question),
            self.in_flight_seconds,
            decide,
            message_id,
        )
        if started.kind == START_BUSY:
            raise ConversationBusyError()

        return started

    def earlier_state(self, started):
        """The state to send with the question: no messages when the checkpoint is current, else
        the stored turns and context.

        Raises when the checkpointer cannot be read or a stale checkpoint cannot be deleted.
        """

        # A new conversation has no checkpoint yet; a current one already holds the turns and
        # context

        if started.created or self.is_current(started):
            return {"messages": []}

        # Nothing answered yet: nothing to restore

        if started.last_answered_turn_id is None:
            return {"messages": []}

        state = self.restore(started.conversation_id)

        return state

    def run_metadata(self, started):
        """Run metadata that tags the run's checkpoint with its turn and the answered turn before
        it.
        """

        # The run's memory holds the answered turns up to last_answered_turn_id, from the checkpoint
        # or a restore

        metadata = {TURN_ID_KEY: started.turn_id, ATTEMPT_KEY: started.attempt}
        if started.last_answered_turn_id is not None:
            metadata[AFTER_TURN_ID_KEY] = started.last_answered_turn_id

        return metadata

    def restore(self, conversation_id):
        """The answered turns the summary does not cover, as chat messages, and the context and
        application flow saved with the newest one.

        The context holds the summary and the last turn it covers, so the rebuilt memory is
        the same as the checkpoint would be and no turn is summarized twice. The flow brings an
        application in progress back after a failed turn, at the step of the last answered turn.
        """

        context = self.store.latest_context(conversation_id)
        through_turn_id = load_context(context).summarized_through_turn_id

        turns = self.store.recent_turns(
            conversation_id, self.max_turns + self.pending_turns, through_turn_id
        )
        state = {
            "messages": turns_to_messages(turns),
            "context": context,
        }

        # The application in progress, if any; the Application Agent checks it before use
        flow = record_flow(self.store.latest_application(conversation_id))
        if flow is not None:
            state["application"] = flow

        return state

    def unsummarized_turns(self, conversation_id, after_turn_id, limit):
        """The oldest answered turns the summary does not cover, each as its chat messages,
        oldest first.
        """

        # Each turn as its question (named after the turn) and answer, as memory holds them

        turns = self.store.oldest_turns(conversation_id, limit, after_turn_id)
        grouped = []
        for turn in turns:
            grouped.append(turns_to_messages([turn]))

        return grouped

    def complete(self, started, answer, context=None, citation_bundle=None, application=None):
        """Save the answer, its context and the Application Agent's part. On failure the run's
        checkpoint is deleted, so memory is never ahead of PostgreSQL.
        """

        try:

            # The summary is saved with the answer in one transaction, so it only advances when the
            # answer is saved

            extra = {}
            if citation_bundle is not None:
                extra["citation_bundle"] = citation_bundle
            if application is not None:
                extra["application"] = application
            self.store.complete_turn(
                started.conversation_id,
                started.turn_id,
                answer,
                context,
                started.attempt,
                **extra,
            )

        except Exception:

            # The checkpoint already holds this answer; is_current() also catches it if this delete
            # fails

            self.forget(started.conversation_id)
            self.fail(started)
            raise

        self.compact(started.conversation_id)

    def fail(self, started):
        """Mark the question failed so a retry reopens it; a failure here is only logged."""

        try:
            self.store.fail_turn(started.conversation_id, started.turn_id, started.attempt)
        except MemoryUnavailableError:
            logger.warning("conversation turn not marked failed")

        self.compact(started.conversation_id)

    def conversations(self, subject, offset, limit):

        page = self.store.conversations(subject, offset, limit)

        return page

    def turns(self, subject, conversation_id, before, limit):
        """A page of answered turns. Raises ConversationNotFoundError for another citizen's
        conversation.
        """

        page = self.store.turns(subject, conversation_id, before, limit)

        return page

    def delete(self, subject, conversation_id):
        """Delete one conversation and its memory. Raises ConversationNotFoundError, or the
        store's error.
        """

        # Check the owner first, so nobody can clear another citizen's memory

        if not self.store.owns(subject, conversation_id):
            raise ConversationNotFoundError()

        # Memory first: if it fails nothing is deleted and the caller retries

        self.checkpointer.delete_thread(conversation_id)
        if not self.store.delete(subject, conversation_id):
            raise ConversationNotFoundError()

        # A run that saved in between would leave state behind, so clear again

        self.forget(conversation_id)

    def delete_all(self, subject):
        """Delete every conversation of the citizen and its memory. Raises the store's error."""

        conversation_ids = self.store.conversation_ids(subject)
        self.checkpointer.prune(conversation_ids, strategy="delete")

        self.store.delete_all(subject)

        # A run that saved in between would leave state behind, so clear again

        try:
            self.checkpointer.prune(conversation_ids, strategy="delete")
        except Exception as error:  # noqa: BLE001

            # Best-effort cache cleanup must preserve encrypted source turns.

            log_failure("short-term memory not deleted", error)

    def close(self):

        self.store.close()

    # Short-term memory

    def is_current(self, started):

        conversation_id = started.conversation_id

        try:
            saved = self.checkpointer.get_tuple(thread_config(conversation_id))

        except MemoryDataError:

            # e.g. sealed with a key that was removed; PostgreSQL rebuilds it

            logger.warning("short-term memory unreadable, rebuilt from conversation turns")
            self.checkpointer.delete_thread(conversation_id)
            return False

        if saved is None:
            return False

        # Current only when the attempt that answered the newest answered turn made it, starting
        # from the turn before

        remembered = saved.metadata.get(TURN_ID_KEY)
        after = saved.metadata.get(AFTER_TURN_ID_KEY)
        same_turns = (
            remembered is not None
            and remembered == started.last_answered_turn_id
            and after == started.second_last_answered_turn_id
        )

        # Checkpoints from before attempts were counted were made by attempt 1

        same_attempt = saved.metadata.get(ATTEMPT_KEY, 1) == (started.last_answered_attempt or 1)
        if same_turns and same_attempt:
            return True

        # A failed or overlapping run, or one whose answer was not saved: delete it, so the restore
        # is not added on top

        self.checkpointer.delete_thread(conversation_id)

        return False

    def compact(self, conversation_id):

        # Best effort: older checkpoints are never read again, and the next run compacts again

        try:
            self.checkpointer.prune([conversation_id], strategy="keep_latest")
        except Exception as error:  # noqa: BLE001

            # Best-effort cache cleanup must preserve encrypted source turns.

            log_failure("short-term memory not compacted", error)

    def forget(self, conversation_id):

        # Best effort: a checkpoint left behind is caught by is_current() on the next question

        try:
            self.checkpointer.delete_thread(conversation_id)
        except Exception as error:  # noqa: BLE001

            # Best-effort cache cleanup must preserve encrypted source turns.

            log_failure("short-term memory not deleted", error)


# Helper functions


def thread_config(conversation_id):

    # The conversation ID is the LangGraph thread ID

    config = {"configurable": {"thread_id": conversation_id}}

    return config


def log_failure(message, error):

    # Only the error type: its text could hold a database address

    logger.warning(message, extra={"error_type": type(error).__name__})
