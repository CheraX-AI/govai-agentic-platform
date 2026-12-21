"""Conversation history routes core-service calls: list, read and delete a citizen's
conversations.
"""

import logging

from fastapi import APIRouter, Depends, Path, Query, Request, Response

from app.api.auth import require_citizen
from app.api.blocks import BLOCKS_VERSION, go_json_size, saved_blocks
from app.api.responses import json_response, not_found, read_request_id, unavailable
from app.api.schemas import (
    CONVERSATION_ID_PATTERN,
    DEFAULT_PAGE_SIZE,
    MAX_OFFSET,
    MAX_PAGE_SIZE,
    ConversationItem,
    ConversationsPage,
    TurnItem,
    TurnsPage,
)
from app.conversations.citations import saved_sources
from app.conversations.models import ConversationNotFoundError
from app.llm.safety import safe_saved_answer

logger = logging.getLogger(__name__)

CONVERSATIONS_PATH = "/api/v1/conversations"

# core-service rejects a history page over 512 KiB

MAX_HISTORY_BYTES = 512 * 1024

# The page as it was before blocks existed: no null block fields

WITHOUT_BLOCKS = {"turns": {"__all__": {"blocks", "blocks_version"}}}

router = APIRouter(prefix=CONVERSATIONS_PATH)


# Routes


@router.get("")
def list_conversations(
    request: Request,
    subject: str = Depends(require_citizen),
    offset: int = Query(default=0, ge=0, le=MAX_OFFSET),
    limit: int = Query(default=DEFAULT_PAGE_SIZE, ge=1, le=MAX_PAGE_SIZE),
):

    request_id = read_request_id(request)
    conversations = request.app.state.conversations
    if conversations is None:
        return unavailable(request_id)

    try:
        summaries, next_offset = conversations.conversations(subject, offset, limit)
    except Exception as error:  # noqa: BLE001

        # Public boundary: return only the fixed service error.

        log_failure("conversation list failed", request_id, error)
        return unavailable(request_id)

    items = []
    for summary in summaries:
        items.append(ConversationItem(**summary.model_dump()))

    page = ConversationsPage(conversations=items, next_offset=next_offset)
    response = json_response(page.model_dump(mode="json"), request_id)

    return response


@router.get("/{conversation_id}/turns")
def list_turns(
    request: Request,
    conversation_id: str = Path(pattern=CONVERSATION_ID_PATTERN),
    subject: str = Depends(require_citizen),
    before: int | None = Query(default=None, ge=1),
    limit: int = Query(default=DEFAULT_PAGE_SIZE, ge=1, le=MAX_PAGE_SIZE),
):

    request_id = read_request_id(request)
    conversations = request.app.state.conversations
    if conversations is None:
        return unavailable(request_id)

    try:
        turns, next_before = conversations.turns(
            subject, conversation_id, before, limit
        )

    except ConversationNotFoundError:
        return not_found(request_id)

    except Exception as error:  # noqa: BLE001

        # Public boundary: return only the fixed service error.

        log_failure("conversation turns failed", request_id, error)
        return unavailable(request_id)

    items = []
    applications = []
    for turn in turns:
        applications.append(turn.application)
        fields = turn.model_dump(exclude={"turn_id", "citation_bundle", "application"})
        fields["answer"] = safe_saved_answer(turn.answer, turn.question)
        fields["sources"] = saved_sources(fields["answer"], turn.citation_bundle)
        items.append(TurnItem(**fields))

    # Blocks are built again from each saved answer and the choices and draft card saved with it

    plain = TurnsPage(turns=items, next_before=next_before).model_dump(
        mode="json", exclude=WITHOUT_BLOCKS
    )
    for item in plain["turns"]:
        if item["sources"] is None:
            del item["sources"]
    content = plain
    if request.app.state.settings.structured_blocks:
        content = page_with_blocks(items, applications, next_before)

        # A page too large for core-service is sent without blocks; the answers are complete either
        # way

        if go_json_size(content) > MAX_HISTORY_BYTES:
            content = plain

    response = json_response(content, request_id)

    return response


@router.delete("/{conversation_id}")
def delete_conversation(
    request: Request,
    conversation_id: str = Path(pattern=CONVERSATION_ID_PATTERN),
    subject: str = Depends(require_citizen),
):

    request_id = read_request_id(request)
    conversations = request.app.state.conversations
    if conversations is None:
        return unavailable(request_id)

    try:
        conversations.delete(subject, conversation_id)

    except ConversationNotFoundError:
        return not_found(request_id)

    except Exception as error:  # noqa: BLE001

        # Public boundary: return only the fixed service error.
        # Nothing or only part was deleted; core-service retries the whole delete

        log_failure("conversation delete failed", request_id, error)
        return unavailable(request_id)

    response = Response(status_code=204)

    return response


@router.delete("")
def delete_all_conversations(request: Request, subject: str = Depends(require_citizen)):

    request_id = read_request_id(request)
    conversations = request.app.state.conversations
    if conversations is None:
        return unavailable(request_id)

    try:
        conversations.delete_all(subject)
    except Exception as error:  # noqa: BLE001

        # Public boundary: return only the fixed service error.

        log_failure("conversation delete all failed", request_id, error)
        return unavailable(request_id)

    response = Response(status_code=204)

    return response


# Helper functions


def page_with_blocks(items, applications, next_before):

    # Each turn gets the blocks its answer would get as a new reply (the intent is not stored), with
    # the Application Agent's card and choices when they were saved

    with_blocks = []
    for item, application in zip(items, applications, strict=True):
        blocks = saved_blocks(item.answer, application)
        if blocks:
            item = item.model_copy(
                update={"blocks_version": BLOCKS_VERSION, "blocks": blocks}
            )
        with_blocks.append(item)

    page = TurnsPage(turns=with_blocks, next_before=next_before).model_dump(
        mode="json", exclude_none=True
    )

    return page


def log_failure(message, request_id, error):

    # Only the error type: its text could hold a database address

    logger.warning(
        message, extra={"request_id": request_id, "error_type": type(error).__name__}
    )
