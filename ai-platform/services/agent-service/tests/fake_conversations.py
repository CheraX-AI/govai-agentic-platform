"""An in-memory ConversationStore for tests; tests/test_memory_live.py checks the real one
behaves the same.
"""

import uuid
from datetime import UTC, datetime, timedelta

from app.conversations.models import (
    COMPLETED,
    FAILED,
    PENDING,
    START_NEW,
    START_REOPEN,
    START_REPLAY,
    ConversationNotFoundError,
    ConversationSummary,
    LastTurn,
    StartedTurn,
    Turn,
)
from app.memory.errors import MemoryUnavailableError

# Fake store


class FakeConversationStore:
    """Plain-text rows in dictionaries; set errors[method] to make that method raise."""

    def __init__(self):

        self.now = datetime(2026, 11, 22, 9, 0, tzinfo=UTC)
        self.conversations_by_id = {}
        self.turn_rows = []
        self.errors = {}
        self.closed = False

    def start_turn(
        self, subject, conversation_id, question, title, in_flight_seconds, decide, message_id=None
    ):

        self.maybe_fail("start_turn")

        # A new conversation, or with a message ID an app-chosen one; an ID already taken is left as
        # it is

        created = False
        if conversation_id is None:
            conversation_id = str(uuid.uuid4())
            created = self.create(subject, conversation_id, title)
        elif message_id is not None:
            created = self.create(subject, conversation_id, title)

        self.check_owned(subject, conversation_id)
        self.fail_stale(conversation_id, in_flight_seconds)
        last = self.turn(conversation_id)
        same = self.turn(conversation_id, message_id) if message_id is not None else None

        kind = decide(last, same)
        target = same if same is not None else last
        if kind == START_NEW:
            if same is not None:
                self.row(same.turn_id)["message_id"] = None
            turn_id = str(uuid.uuid4())
            self.turn_rows.append(
                {
                    "seq": len(self.turn_rows) + 1,
                    "turn_id": turn_id,
                    "conversation_id": conversation_id,
                    "status": PENDING,
                    "question": question,
                    "answer": None,
                    "attempt": 1,
                    "message_id": message_id,
                    "created_at": self.now,
                    "updated_at": self.now,
                    "answered_at": None,
                }
            )
            started = StartedTurn(
                conversation_id=conversation_id, kind=kind, turn_id=turn_id, created=created
            )

        elif kind == START_REOPEN:
            row = self.row(target.turn_id)
            row["status"], row["updated_at"], row["attempt"] = PENDING, self.now, row["attempt"] + 1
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

        answered = self.answered_rows(conversation_id)
        started = started.model_copy(
            update={
                "last_answered_turn_id": answered[0]["turn_id"] if answered else None,
                "second_last_answered_turn_id": answered[1]["turn_id"]
                if len(answered) > 1
                else None,
                "last_answered_attempt": answered[0]["attempt"] if answered else None,
            }
        )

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

        self.maybe_fail("complete_turn")
        row = self.row(turn_id)
        if (
            row is None
            or row["conversation_id"] != conversation_id
            or row["status"] != PENDING
            or row["attempt"] != attempt
        ):
            raise MemoryUnavailableError("The turn is no longer pending for this attempt")

        row.update(
            citation_bundle=citation_bundle.model_copy(deep=True) if citation_bundle else None,
            status=COMPLETED,
            answer=answer,
            context=context or None,
            application=application or None,
            answered_at=self.now,
            updated_at=self.now,
        )
        self.conversations_by_id[conversation_id]["last_turn_at"] = self.now

    def fail_turn(self, conversation_id, turn_id, attempt=1):

        self.maybe_fail("fail_turn")
        row = self.row(turn_id)
        if row is not None and row["status"] == PENDING and row["attempt"] == attempt:
            row.update(status=FAILED, updated_at=self.now)

    def latest_context(self, conversation_id):

        self.maybe_fail("latest_context")
        context = None
        for row in self.turn_rows:
            if row["conversation_id"] == conversation_id and row["status"] == COMPLETED:
                context = row.get("context")

        return context

    def latest_application(self, conversation_id):

        self.maybe_fail("latest_application")
        application = None
        for row in self.turn_rows:
            if row["conversation_id"] == conversation_id and row["status"] == COMPLETED:
                application = row.get("application")

        return application

    def recent_turns(self, conversation_id, limit, after_turn_id=None):

        self.maybe_fail("recent_turns")
        turns = self.turns_after(conversation_id, after_turn_id)[-limit:]

        return turns

    def oldest_turns(self, conversation_id, limit, after_turn_id=None):

        self.maybe_fail("oldest_turns")
        turns = self.turns_after(conversation_id, after_turn_id)[:limit]

        return turns

    def turns(self, subject, conversation_id, before, limit):

        self.maybe_fail("turns")
        self.check_owned(subject, conversation_id)

        older = []
        for turn in self.completed(conversation_id):
            if before is None or turn.seq < before:
                older.append(turn)

        page = older[-limit:]
        next_before = page[0].seq if len(older) > limit else None

        return page, next_before

    def conversations(self, subject, offset, limit):

        self.maybe_fail("conversations")
        owned = []
        for conversation_id, row in self.conversations_by_id.items():
            if row["owner"] == subject and self.completed(conversation_id):
                owned.append(
                    ConversationSummary(
                        id=conversation_id,
                        title=row["title"],
                        created_at=row["created_at"],
                        last_turn_at=row["last_turn_at"],
                    )
                )

        owned.sort(key=lambda summary: (summary.last_turn_at, summary.id), reverse=True)
        page = owned[offset : offset + limit]
        next_offset = offset + limit if len(owned) > offset + limit else None

        return page, next_offset

    def owns(self, subject, conversation_id):

        self.maybe_fail("owns")
        row = self.conversations_by_id.get(conversation_id)

        return row is not None and row["owner"] == subject

    def conversation_ids(self, subject):

        ids = []
        for conversation_id, row in self.conversations_by_id.items():
            if row["owner"] == subject:
                ids.append(conversation_id)

        return ids

    def delete(self, subject, conversation_id):

        self.maybe_fail("delete")
        if not self.owns(subject, conversation_id):
            return False

        del self.conversations_by_id[conversation_id]
        self.turn_rows = [
            row for row in self.turn_rows if row["conversation_id"] != conversation_id
        ]

        return True

    def delete_all(self, subject):

        self.maybe_fail("delete_all")
        for conversation_id in self.conversation_ids(subject):
            self.delete(subject, conversation_id)

    def close(self):

        self.closed = True

    # Test controls

    def advance(self, seconds):

        self.now = self.now + timedelta(seconds=seconds)

    def statuses(self, conversation_id):

        found = []
        for row in self.turn_rows:
            if row["conversation_id"] == conversation_id:
                found.append(row["status"])

        return found

    # Helpers

    def maybe_fail(self, method):

        error = self.errors.get(method)
        if error is not None:
            raise error

    def check_owned(self, subject, conversation_id):

        row = self.conversations_by_id.get(conversation_id)
        if row is None or row["owner"] != subject:
            raise ConversationNotFoundError()

    def fail_stale(self, conversation_id, in_flight_seconds):

        for row in self.turn_rows:
            stale = self.now - row["updated_at"] > timedelta(seconds=in_flight_seconds)
            if row["conversation_id"] == conversation_id and row["status"] == PENDING and stale:
                row.update(status=FAILED, updated_at=self.now)

    def create(self, subject, conversation_id, title):

        # True when this call created it; an ID already taken, by anyone, is left as it is

        if conversation_id in self.conversations_by_id:
            return False

        self.conversations_by_id[conversation_id] = {
            "owner": subject,
            "title": title,
            "created_at": self.now,
            "last_turn_at": self.now,
        }

        return True

    def turn(self, conversation_id, message_id=None):

        # The newest turn, or the one the app sent with message_id

        rows = []
        for row in self.turn_rows:
            if row["conversation_id"] == conversation_id and (
                message_id is None or row.get("message_id") == message_id
            ):
                rows.append(row)

        if not rows:
            return None

        row = rows[-1]
        age = (self.now - row["answered_at"]).total_seconds() if row["answered_at"] else None
        found = LastTurn(
            turn_id=row["turn_id"],
            status=row["status"],
            question=row["question"],
            answer=row["answer"],
            answer_age_seconds=age,
            citation_bundle=row.get("citation_bundle"),
            application=row.get("application") if row["answer"] is not None else None,
        )

        return found

    def turns_after(self, conversation_id, after_turn_id):

        # Like the SQL: only turns after after_turn_id's seq, or all when it is unknown

        through = self.row(after_turn_id) if after_turn_id is not None else None
        after_seq = (
            through["seq"]
            if through is not None and through["conversation_id"] == conversation_id
            else 0
        )

        later = []
        for turn in self.completed(conversation_id):
            if turn.seq > after_seq:
                later.append(turn)

        return later

    def answered_rows(self, conversation_id):

        # Answered turns, newest first

        rows = []
        for row in reversed(self.turn_rows):
            if row["conversation_id"] == conversation_id and row["status"] == COMPLETED:
                rows.append(row)

        return rows

    def row(self, turn_id):

        for row in self.turn_rows:
            if row["turn_id"] == turn_id:
                return row

        return None

    def completed(self, conversation_id):

        turns = []
        for row in self.turn_rows:
            if row["conversation_id"] == conversation_id and row["status"] == COMPLETED:
                turns.append(
                    Turn(
                        seq=row["seq"],
                        turn_id=row["turn_id"],
                        question=row["question"],
                        answer=row["answer"],
                        created_at=row["created_at"],
                        answered_at=row["answered_at"],
                        citation_bundle=row.get("citation_bundle"),
                        application=row.get("application"),
                    )
                )

        return turns
