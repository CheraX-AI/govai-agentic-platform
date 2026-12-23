"""Conversation and turn types, and the errors the conversation feature raises."""

from datetime import datetime

from pydantic import BaseModel, ConfigDict

from app.conversations.citations import CitationBundle

# Turn status

PENDING = "pending"
COMPLETED = "completed"
FAILED = "failed"

# What starting a turn decided

START_NEW = "new"
START_REOPEN = "reopen"
START_REPLAY = "replay"
START_BUSY = "busy"


# Errors


class ConversationNotFoundError(Exception):
    """The conversation does not exist or belongs to another citizen (the same answer for both)."""


class ConversationBusyError(Exception):
    """A question of this conversation is still being answered."""


# Models


class LastTurn(BaseModel):
    """The newest turn of a conversation, as the start rules need it."""

    model_config = ConfigDict(frozen=True)

    turn_id: str
    status: str
    question: str | None
    answer: str | None = None
    answer_age_seconds: float | None = None
    citation_bundle: CitationBundle | None = None

    # The Application Agent's part of the answer (see app/conversations/application.py)

    application: dict | None = None


class StartedTurn(BaseModel):
    """The outcome of starting a turn: a pending turn to answer, a stored answer, or busy."""

    model_config = ConfigDict(frozen=True)

    conversation_id: str
    kind: str
    turn_id: str | None = None
    created: bool = False
    replayed_answer: str | None = None
    replayed_citations: CitationBundle | None = None
    replayed_application: dict | None = None

    # Raised each time a failed turn is reopened; only this attempt may save or fail the turn

    attempt: int = 1

    # The newest two answered turns when the question was started (None for none), and the attempt
    # that answered the newest

    last_answered_turn_id: str | None = None
    second_last_answered_turn_id: str | None = None
    last_answered_attempt: int | None = None


class Turn(BaseModel):
    """One answered question of a conversation; turn_id is internal and never shown in history."""

    model_config = ConfigDict(frozen=True)

    seq: int
    turn_id: str
    question: str
    answer: str
    created_at: datetime
    answered_at: datetime | None = None
    citation_bundle: CitationBundle | None = None

    # The Application Agent's part, so history shows the draft card and choices again

    application: dict | None = None


class ConversationSummary(BaseModel):
    """One conversation in a citizen's list; title is None when it cannot be decrypted."""

    model_config = ConfigDict(frozen=True)

    id: str
    title: str | None
    created_at: datetime
    last_turn_at: datetime
