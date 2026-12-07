"""Request and response models: the contract with core-service (keep in sync with
backend/pkg/chatcontract).
"""

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, StrictInt, StrictStr, model_validator

from app.agents.knowledge_agent.schemas import AnswerSource
from app.agents.knowledge_agent.validation import MAX_QUESTION_LENGTH
from app.api.blocks import BLOCKS_VERSION, MAX_REPLY_BYTES, Blocks, go_json_size

# The same limit everywhere (chatcontract, the apps, the knowledge service): what the search accepts

MAX_MESSAGE_LENGTH = MAX_QUESTION_LENGTH

# A canonical lowercase UUID (versions 1-8, RFC variant), the same rule as
# chatcontract.ValidConversationID

CONVERSATION_ID_PATTERN = (
    r"^[0-9a-f]{8}-[0-9a-f]{4}-[1-8][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$"
)

# History pages

MAX_PAGE_SIZE = 50
DEFAULT_PAGE_SIZE = 20
MAX_OFFSET = 10000


# Models


class BlocksFields(BaseModel):
    """Optional blocks and version travel together; the answer stays complete."""

    # The same strict top-level fields as core-service's decoder

    model_config = ConfigDict(extra="forbid")

    blocks_version: StrictInt | None = None
    blocks: Blocks | None = None

    @model_validator(mode="after")
    def check_blocks(self):

        # Both or neither, and only version 1

        if (self.blocks is None) != (self.blocks_version is None):
            raise ValueError("blocks and blocks_version must be sent together")
        if self.blocks_version is not None and self.blocks_version != BLOCKS_VERSION:
            raise ValueError("unknown blocks_version")

        return self


class ChatRequest(BaseModel):
    """One citizen question, and the conversation it belongs to.

    Without conversation_id the agent creates a new conversation for the citizen
    (the X-GovAI-Citizen header). With one, the agent checks that it belongs to
    that citizen. message_id is chosen by the app for each question and sent again
    on every retry of it; with it, an unknown conversation_id creates that
    conversation, and a retry gets the stored answer instead of a second run. No
    history is sent: the agent keeps it.
    """

    model_config = ConfigDict(extra="forbid")

    message: StrictStr = Field(min_length=1, max_length=MAX_MESSAGE_LENGTH)
    conversation_id: StrictStr | None = Field(
        default=None, pattern=CONVERSATION_ID_PATTERN
    )
    message_id: StrictStr | None = Field(default=None, pattern=CONVERSATION_ID_PATTERN)


class ChatResponse(BlocksFields):
    """The reply with optional validated blocks and source references."""

    answer: str = Field(min_length=1)
    conversation_id: str | None = None
    sources: list[AnswerSource] | None = None


class ConversationItem(BaseModel):
    """One conversation in the citizen's list, newest activity first."""

    id: str
    title: str | None
    created_at: datetime
    last_turn_at: datetime


class ConversationsPage(BaseModel):
    conversations: list[ConversationItem]
    next_offset: int | None = None


class TurnItem(BlocksFields):
    """An answered question ordered by seq; blocks are derived from its answer."""

    seq: int
    question: str
    answer: str
    created_at: datetime
    answered_at: datetime | None = None
    sources: list[AnswerSource] | None = None


class TurnsPage(BaseModel):
    """Turns oldest first; pass next_before as before to read the older page."""

    turns: list[TurnItem]
    next_before: int | None = None


# Public functions


def to_chat_response(reply, conversation_id=None, blocks=None, sources=None):
    """Build a reply with optional checked blocks and validated source references."""

    response = ChatResponse(
        answer=reply, conversation_id=conversation_id, sources=sources
    )

    # Blocks only when the whole reply still fits core-service's limit; the answer alone always goes

    if blocks:
        with_blocks = response.model_copy(
            update={"blocks_version": BLOCKS_VERSION, "blocks": blocks}
        )
        if (
            go_json_size(with_blocks.model_dump(mode="json", exclude_none=True))
            <= MAX_REPLY_BYTES
        ):
            response = with_blocks

    return response


def answer_sources(result, answer):
    """Never attach a previous answer's citations to different reply text."""

    knowledge = result.get("knowledge_answer")
    if not isinstance(knowledge, dict) or knowledge.get("answer") != answer:
        return None
    sources = knowledge.get("sources")
    return (
        [AnswerSource.model_validate(source) for source in sources] if sources else None
    )
