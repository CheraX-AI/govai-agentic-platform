"""PostgreSQL storage of conversations and every turn, with questions, answers and context sealed
by the key ring.
"""

import json
import logging
import uuid

from psycopg import Error as DatabaseError
from psycopg_pool import ConnectionPool

from app.conversations.citations import CitationBundle, check_citation_bundle
from app.conversations.models import (
    COMPLETED,
    START_NEW,
    START_REOPEN,
    START_REPLAY,
    ConversationNotFoundError,
    ConversationSummary,
    LastTurn,
    StartedTurn,
    Turn,
)
from app.memory.config import CONNECTION_OPTIONS
from app.memory.encryption import field_aad
from app.memory.errors import MemoryDataError, MemoryUnavailableError

logger = logging.getLogger(__name__)

# The tables scripts/memory_tables.sql creates

TABLES = ("conversations", "conversation_turns")

UNAVAILABLE_MESSAGE = (
    "Conversation database is unreachable, not set up, or refused the change"
)

TURN_COLUMNS = (
    "seq, turn_id::text AS turn_id, question_ciphertext, answer_ciphertext, "
    "citations_ciphertext, application_ciphertext, created_at, answered_at"
)


# Store


class ConversationStore:
    """Conversations and their turns. Every database error becomes MemoryUnavailableError."""

    def __init__(self, pool, ring):

        self.pool = pool
        self.ring = ring

    def start_turn(
        self,
        subject,
        conversation_id,
        question,
        title,
        in_flight_seconds,
        decide,
        message_id=None,
    ):
        """Create or check the conversation, then save the question as decide(last turn, turn
        with message_id) says.

        One transaction, with the conversation row locked, so two requests of one conversation
        never start turns at the same time. With a message_id, an unknown conversation_id is
        created for the citizen (the app chose it). Raises ConversationNotFoundError.
        """

        try:
            with self.pool.connection() as connection, connection.transaction():
                created = False
                if conversation_id is None:
                    # A new conversation, owned by the citizen who asked

                    conversation_id = str(uuid.uuid4())
                    created = self.create(connection, subject, conversation_id, title)
                elif message_id is not None:
                    # The app chose the ID; a retry, or another citizen's ID, finds the row already
                    # there

                    created = self.create(connection, subject, conversation_id, title)

                # Another citizen's conversation is "not found", whoever created it

                self.lock_owned(connection, subject, conversation_id)
                self.fail_stale(connection, conversation_id, in_flight_seconds)
                last = self.read_turn(connection, conversation_id)
                same = (
                    self.read_turn(connection, conversation_id, message_id)
                    if message_id is not None
                    else None
                )
                answered = self.read_last_answered(connection, conversation_id)

                started = self.apply(
                    connection,
                    conversation_id,
                    question,
                    created,
                    last,
                    same,
                    decide(last, same),
                    message_id,
                )
                started = started.model_copy(update=answered)

        except DatabaseError:
            raise MemoryUnavailableError(UNAVAILABLE_MESSAGE) from None

        return started

    def complete_turn(
        self,
        conversation_id,
        turn_id,
        answer,
        context=None,
        attempt=1,
        citation_bundle=None,
        application=None,
    ):
        """Save the answer, the conversation context after it and the Application Agent's part.

        Only the attempt that is still pending may save, so a stale run never
        overwrites a newer one. Raises MemoryUnavailableError otherwise.
        """

        sealed = self.ring.seal_text(
            answer, field_aad(conversation_id, turn_id, "answer")
        )

        bundle = check_citation_bundle(answer, citation_bundle)
        sealed_citations = None
        if bundle is not None:
            sealed_citations = self.ring.seal_text(
                bundle.model_dump_json(),
                field_aad(conversation_id, turn_id, "citations"),
            )

        # The context is saved with its answer, so a restore always matches the newest completed
        # turn

        sealed_context = None
        if context:
            sealed_context = self.ring.seal_text(
                json.dumps(context, ensure_ascii=False),
                field_aad(conversation_id, turn_id, "context"),
            )

        sealed_application = None
        if application:
            sealed_application = self.ring.seal_text(
                json.dumps(application, ensure_ascii=False),
                field_aad(conversation_id, turn_id, "application"),
            )

        try:
            with self.pool.connection() as connection, connection.transaction():
                updated = connection.execute(
                    (
                        "UPDATE conversation_turns SET status = 'completed', answer_ciphertext = "
                        "%s, context_ciphertext = %s, citations_ciphertext = %s, "
                        "application_ciphertext = %s, answered_at = clock_timestamp() WHERE "
                        "turn_id = %s AND conversation_id = %s AND status = 'pending' AND attempt = %s"
                    ),
                    (
                        sealed,
                        sealed_context,
                        sealed_citations,
                        sealed_application,
                        turn_id,
                        conversation_id,
                        attempt,
                    ),
                ).rowcount
                if updated != 1:
                    raise MemoryUnavailableError(
                        "The turn is no longer pending for this attempt"
                    )

                connection.execute(
                    "UPDATE conversations SET last_turn_at = clock_timestamp() WHERE id = %s",
                    (conversation_id,),
                )

        except DatabaseError:
            raise MemoryUnavailableError(UNAVAILABLE_MESSAGE) from None

    def fail_turn(self, conversation_id, turn_id, attempt=1):
        """Mark the question failed, so a retry reopens it; a stale attempt changes nothing."""

        self.run(
            "UPDATE conversation_turns SET status = 'failed' "
            "WHERE turn_id = %s AND conversation_id = %s AND status = 'pending' AND attempt = %s",
            (turn_id, conversation_id, attempt),
        )

    def recent_turns(self, conversation_id, limit, after_turn_id=None):
        """The newest answered turns after after_turn_id (all when None or unknown), oldest first.

        The caller has already checked ownership.
        """

        # The newest first, so the limit keeps the latest turns; then oldest first again

        rows = self.fetch_turns_after(
            conversation_id, after_turn_id, limit, newest_first=True
        )
        turns = self.open_turns(conversation_id, reversed(rows))

        return turns

    def oldest_turns(self, conversation_id, limit, after_turn_id=None):
        """The oldest answered turns after after_turn_id (all when None or unknown), oldest
        first; the caller has checked ownership.
        """

        rows = self.fetch_turns_after(
            conversation_id, after_turn_id, limit, newest_first=False
        )
        turns = self.open_turns(conversation_id, rows)

        return turns

    def latest_context(self, conversation_id):
        """The context saved with the newest completed turn, as a dict; None when there is none
        or it is unreadable.
        """

        rows = self.fetch(
            "SELECT turn_id::text AS turn_id, context_ciphertext FROM conversation_turns "
            "WHERE conversation_id = %s AND status = 'completed' ORDER BY seq DESC LIMIT 1",
            (conversation_id,),
        )
        if not rows or rows[0]["context_ciphertext"] is None:
            return None

        # An unreadable context only loses the context; the turns are still restored

        text = self.open_or_none(
            rows[0]["context_ciphertext"],
            field_aad(conversation_id, rows[0]["turn_id"], "context"),
        )
        if text is None:
            logger.warning("conversation context unreadable, left out")
            return None

        context = json.loads(text)

        return context

    def latest_application(self, conversation_id):
        """The Application Agent's part of the newest completed turn, as a dict; None when there is
        none or it is unreadable.
        """

        rows = self.fetch(
            "SELECT turn_id::text AS turn_id, application_ciphertext FROM conversation_turns "
            "WHERE conversation_id = %s AND status = 'completed' ORDER BY seq DESC LIMIT 1",
            (conversation_id,),
        )
        if not rows:
            return None

        application = self.open_application(
            rows[0]["application_ciphertext"], conversation_id, rows[0]["turn_id"]
        )

        return application

    def turns(self, subject, conversation_id, before, limit):
        """A page of answered turns, oldest first, and the seq to pass as before for the next
        page.
        """

        try:
            with self.pool.connection() as connection:
                self.check_owned(connection, subject, conversation_id)
                rows = connection.execute(
                    f"SELECT {TURN_COLUMNS} FROM conversation_turns "
                    "WHERE conversation_id = %s AND status = 'completed' "
                    "AND (%s::bigint IS NULL OR seq < %s) "
                    "ORDER BY seq DESC LIMIT %s",
                    (conversation_id, before, before, limit + 1),
                ).fetchall()

        except DatabaseError:
            raise MemoryUnavailableError(UNAVAILABLE_MESSAGE) from None

        # One row more than the page shows whether there is an older page

        page = rows[:limit]
        next_before = page[-1]["seq"] if len(rows) > limit else None
        turns = self.open_turns(conversation_id, reversed(page))

        return turns, next_before

    def conversations(self, subject, offset, limit):
        """A page of the citizen's conversations, newest first, and the offset of the next page."""

        # Only conversations with an answer: one whose first question failed or is still pending is
        # not shown

        rows = self.fetch(
            (
                "SELECT id::text AS id, title_ciphertext, created_at, last_turn_at FROM "
                "conversations c WHERE owner_subject = %s AND EXISTS (SELECT 1 FROM "
                "conversation_turns t WHERE t.conversation_id = c.id AND t.status = 'completed') "
                "ORDER BY last_turn_at DESC, id DESC LIMIT %s OFFSET %s"
            ),
            (subject, limit + 1, offset),
        )

        summaries = []
        for row in rows[:limit]:
            summaries.append(
                ConversationSummary(
                    id=row["id"],
                    title=self.open_or_none(
                        row["title_ciphertext"], field_aad(row["id"], "title")
                    ),
                    created_at=row["created_at"],
                    last_turn_at=row["last_turn_at"],
                )
            )

        next_offset = offset + limit if len(rows) > limit else None

        return summaries, next_offset

    def owns(self, subject, conversation_id):

        rows = self.fetch(
            "SELECT 1 FROM conversations WHERE id = %s AND owner_subject = %s",
            (conversation_id, subject),
        )

        return bool(rows)

    def conversation_ids(self, subject):

        rows = self.fetch(
            "SELECT id::text AS id FROM conversations WHERE owner_subject = %s",
            (subject,),
        )

        ids = []
        for row in rows:
            ids.append(row["id"])

        return ids

    def delete(self, subject, conversation_id):
        """Delete one conversation and its turns; False when the citizen has no such
        conversation.
        """

        rows = self.fetch(
            "DELETE FROM conversations WHERE id = %s AND owner_subject = %s RETURNING id",
            (conversation_id, subject),
        )

        return bool(rows)

    def delete_all(self, subject):

        self.run("DELETE FROM conversations WHERE owner_subject = %s", (subject,))

    def close(self):

        self.pool.close()

    # Turn steps

    def lock_owned(self, connection, subject, conversation_id):

        # Lock the conversation row for this transaction; another citizen's conversation is "not
        # found"

        row = connection.execute(
            "SELECT id FROM conversations WHERE id = %s AND owner_subject = %s FOR UPDATE",
            (conversation_id, subject),
        ).fetchone()
        if row is None:
            raise ConversationNotFoundError()

    def check_owned(self, connection, subject, conversation_id):

        row = connection.execute(
            "SELECT 1 FROM conversations WHERE id = %s AND owner_subject = %s",
            (conversation_id, subject),
        ).fetchone()
        if row is None:
            raise ConversationNotFoundError()

    def fail_stale(self, connection, conversation_id, in_flight_seconds):

        # A question pending longer than any request can take was abandoned

        connection.execute(
            (
                "UPDATE conversation_turns SET status = 'failed' WHERE conversation_id = %s AND "
                "status = 'pending' AND updated_at < clock_timestamp() - make_interval(secs => "
                "%s)"
            ),
            (conversation_id, in_flight_seconds),
        )

    def create(self, connection, subject, conversation_id, title):

        # True when this request created it; an ID already taken, by anyone, is left as it is

        sealed_title = (
            self.ring.seal_text(title, field_aad(conversation_id, "title"))
            if title
            else None
        )
        row = connection.execute(
            "INSERT INTO conversations (id, owner_subject, title_ciphertext) VALUES (%s, %s, %s) "
            "ON CONFLICT (id) DO NOTHING RETURNING id",
            (conversation_id, subject, sealed_title),
        ).fetchone()
        created = row is not None

        return created

    def read_turn(self, connection, conversation_id, message_id=None):

        # The newest turn, or the turn the app sent with message_id

        row = connection.execute(
            (
                "SELECT turn_id::text AS turn_id, status, question_ciphertext, "
                "answer_ciphertext, citations_ciphertext, application_ciphertext, "
                "extract(epoch FROM clock_timestamp() - "
                "answered_at)::float AS answer_age_seconds FROM conversation_turns WHERE "
                "conversation_id = %s AND (%s::uuid IS NULL OR client_message_id = %s::uuid) "
                "ORDER BY seq DESC LIMIT 1"
            ),
            (conversation_id, message_id, message_id),
        ).fetchone()
        if row is None:
            return None

        # An unreadable question counts as a different one, so a new turn is started

        turn_id = row["turn_id"]
        answer = None
        if row["status"] == COMPLETED:
            answer = self.open_or_none(
                row["answer_ciphertext"], field_aad(conversation_id, turn_id, "answer")
            )

        last = LastTurn(
            turn_id=turn_id,
            status=row["status"],
            question=self.open_or_none(
                row["question_ciphertext"],
                field_aad(conversation_id, turn_id, "question"),
            ),
            answer=answer,
            answer_age_seconds=row["answer_age_seconds"],
            citation_bundle=self.open_citations(
                row.get("citations_ciphertext"), conversation_id, turn_id, answer
            )
            if answer is not None
            else None,
            application=self.open_application(
                row.get("application_ciphertext"), conversation_id, turn_id
            )
            if answer is not None
            else None,
        )

        return last

    def read_last_answered(self, connection, conversation_id):

        # The newest two answered turns (None when missing) and the attempt that answered the newest

        rows = connection.execute(
            "SELECT turn_id::text AS turn_id, attempt FROM conversation_turns "
            "WHERE conversation_id = %s AND status = 'completed' ORDER BY seq DESC LIMIT 2",
            (conversation_id,),
        ).fetchall()

        answered = {
            "last_answered_turn_id": None,
            "second_last_answered_turn_id": None,
            "last_answered_attempt": None,
        }
        if rows:
            answered["last_answered_turn_id"] = rows[0]["turn_id"]
            answered["last_answered_attempt"] = rows[0]["attempt"]
        if len(rows) > 1:
            answered["second_last_answered_turn_id"] = rows[1]["turn_id"]

        return answered

    def apply(
        self,
        connection,
        conversation_id,
        question,
        created,
        last,
        same,
        kind,
        message_id,
    ):

        # The turn a retry names by its message ID, otherwise the newest turn

        target = same if same is not None else last

        # A new pending turn, the failed turn reopened, a stored answer, or busy (nothing written)

        if kind == START_NEW:
            # The message ID moves from an older turn to the new one, so the next retry finds the
            # new one

            if same is not None:
                connection.execute(
                    "UPDATE conversation_turns SET client_message_id = NULL WHERE turn_id = %s",
                    (same.turn_id,),
                )

            turn_id = str(uuid.uuid4())
            connection.execute(
                (
                    "INSERT INTO conversation_turns (turn_id, conversation_id, "
                    "question_ciphertext, client_message_id) VALUES (%s, %s, %s, %s)"
                ),
                (
                    turn_id,
                    conversation_id,
                    self.ring.seal_text(
                        question, field_aad(conversation_id, turn_id, "question")
                    ),
                    message_id,
                ),
            )
            started = StartedTurn(
                conversation_id=conversation_id,
                kind=kind,
                turn_id=turn_id,
                created=created,
            )

        elif kind == START_REOPEN:
            # A new attempt number, so the earlier attempt can no longer save or fail this turn

            row = connection.execute(
                (
                    "UPDATE conversation_turns SET status = 'pending', attempt = attempt + 1 "
                    "WHERE turn_id = %s RETURNING attempt"
                ),
                (target.turn_id,),
            ).fetchone()
            started = StartedTurn(
                conversation_id=conversation_id,
                kind=kind,
                turn_id=target.turn_id,
                attempt=row["attempt"],
            )

        elif kind == START_REPLAY:
            started = StartedTurn(
                conversation_id=conversation_id,
                kind=kind,
                turn_id=target.turn_id,
                replayed_answer=target.answer,
                replayed_citations=target.citation_bundle,
                replayed_application=target.application,
            )

        else:
            started = StartedTurn(conversation_id=conversation_id, kind=kind)

        return started

    # Query helpers

    def run(self, query, params):

        try:
            with self.pool.connection() as connection:
                connection.execute(query, params)

        except DatabaseError:
            raise MemoryUnavailableError(UNAVAILABLE_MESSAGE) from None

    def fetch(self, query, params):

        try:
            with self.pool.connection() as connection:
                rows = connection.execute(query, params).fetchall()

        except DatabaseError:
            raise MemoryUnavailableError(UNAVAILABLE_MESSAGE) from None

        return rows

    def fetch_turns_after(self, conversation_id, after_turn_id, limit, newest_first):

        # Turns up to after_turn_id are in the summary; an unknown ID counts as none, so nothing is
        # lost

        order = "DESC" if newest_first else "ASC"
        rows = self.fetch(
            f"SELECT {TURN_COLUMNS} FROM conversation_turns "
            "WHERE conversation_id = %s AND status = 'completed' AND seq > COALESCE("
            "(SELECT seq FROM conversation_turns WHERE turn_id = %s AND conversation_id = %s), 0) "
            f"ORDER BY seq {order} LIMIT %s",
            (conversation_id, after_turn_id, conversation_id, limit),
        )

        return rows

    def open_turns(self, conversation_id, rows):

        # Turns that cannot be decrypted (an unknown key or changed data) are left out and counted

        turns = []
        unreadable = 0
        for row in rows:
            try:
                answer = self.ring.unseal_text(
                    row["answer_ciphertext"],
                    field_aad(conversation_id, row["turn_id"], "answer"),
                )
                turns.append(
                    Turn(
                        seq=row["seq"],
                        turn_id=row["turn_id"],
                        question=self.ring.unseal_text(
                            row["question_ciphertext"],
                            field_aad(conversation_id, row["turn_id"], "question"),
                        ),
                        answer=answer,
                        citation_bundle=self.open_citations(
                            row.get("citations_ciphertext"),
                            conversation_id,
                            row["turn_id"],
                            answer,
                        ),
                        application=self.open_application(
                            row.get("application_ciphertext"), conversation_id, row["turn_id"]
                        ),
                        created_at=row["created_at"],
                        answered_at=row["answered_at"],
                    )
                )
            except MemoryDataError:
                unreadable += 1

        if unreadable:
            logger.warning(
                "conversation turns unreadable, left out", extra={"count": unreadable}
            )

        return turns

    def open_citations(self, sealed, conversation_id, turn_id, answer):
        if sealed is None:
            return None
        try:
            text = self.ring.unseal_text(
                sealed, field_aad(conversation_id, turn_id, "citations")
            )
            return check_citation_bundle(
                answer, CitationBundle.model_validate_json(text)
            )
        except (MemoryDataError, ValueError, TypeError, UnicodeError):
            logger.warning("saved citation metadata unreadable, left out")
            return None

    def open_application(self, sealed, conversation_id, turn_id):

        # Only the card, choices or flow are lost when unreadable; the answer is still shown

        text = self.open_or_none(sealed, field_aad(conversation_id, turn_id, "application"))
        if text is None:
            return None

        try:
            application = json.loads(text)
        except ValueError:
            logger.warning("saved application part unreadable, left out")
            return None

        application = application if isinstance(application, dict) else None

        return application

    def open_or_none(self, sealed, aad):

        if sealed is None:
            return None

        try:
            text = self.ring.unseal_text(sealed, aad)
        except MemoryDataError:
            return None

        return text


# Public functions


def open_conversation_store(settings, ring):
    """Connect to the conversation database and check its tables. Raises MemoryUnavailableError."""

    # The pool opens its connections now, so a wrong URL stops startup

    pool = ConnectionPool(
        conninfo=settings.database_url.get_secret_value(),
        min_size=settings.pool_min_size,
        max_size=settings.pool_max_size,
        timeout=settings.pool_timeout_seconds,
        kwargs=CONNECTION_OPTIONS,
        check=ConnectionPool.check_connection,
        open=False,
    )

    try:
        # Connect and check the tables before the API accepts requests
        pool.open(wait=True, timeout=settings.pool_timeout_seconds)
        check_tables(pool)

    except DatabaseError:
        # The error text can hold the host or login, so it is dropped

        pool.close()
        raise MemoryUnavailableError(
            "Conversation database is unreachable or not set up (see README, Conversations "
            "and memory)"
        ) from None

    store = ConversationStore(pool, ring)

    return store


# Helper functions


def check_tables(pool):

    # Each table must exist and be readable by the runtime login

    with pool.connection() as connection:
        for table in TABLES:
            connection.execute(f"SELECT 1 FROM {table} LIMIT 1")

        # Columns added by newer versions of memory_tables.sql; without them setup must be run again

        connection.execute(
            "SELECT context_ciphertext, citations_ciphertext, application_ciphertext, attempt, "
            "client_message_id FROM conversation_turns LIMIT 1"
        )
