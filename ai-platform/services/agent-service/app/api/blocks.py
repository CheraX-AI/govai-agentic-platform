"""Structured answer blocks, version 1: the same rules as backend/pkg/chatcontract/blocks.go."""

import json
import logging
import re
import unicodedata
from typing import Annotated, Literal

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    StrictBool,
    StrictStr,
    TypeAdapter,
    ValidationError,
)

from app.agents.knowledge_agent.blocks_builder import build_blocks
from app.conversations.application import record_layout

logger = logging.getLogger(__name__)

BLOCKS_VERSION = 1
MAX_BLOCKS = 12
MAX_BLOCK_ITEMS = 20
MAX_TEXT_LENGTH = 2000
MAX_LABEL_LENGTH = 300
MAX_URL_LENGTH = 2048
MIN_CLARIFY_OPTIONS = 2
MAX_CLARIFY_OPTIONS = 6
MAX_FOLLOW_UPS = 4

# An application draft card: a lowercase UUID and form field names, as core-service writes them
DRAFT_ID_PATTERN = r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$"
FIELD_NAME_PATTERN = r"^[a-z][a-z0-9_]{0,63}$"

# The question above an Application Agent reply's choices; the reply text already asks it in full
CHOICE_QUESTION = "Choose an option"

# core-service rejects a reply over 64 KiB, measured as Go encodes it
MAX_REPLY_BYTES = 64 * 1024

HTTPS_PREFIX = "https://"
LABEL_CHARACTERS = set("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-")
MAX_HOST_LABEL_LENGTH = 63

# Zero-width characters a value may not consist of alone (ZWJ inside real Sinhala or Tamil words is fine)
ZERO_WIDTH = {chr(0x200B), chr(0x200C), chr(0x200D), chr(0x2060), chr(0xFEFF)}

# Plain ASCII only, so a mailto link cannot carry ?, &, = or % parameters
EMAIL_PATTERN = re.compile(r"^[A-Za-z0-9._+-]+@[A-Za-z0-9-]+([.][A-Za-z0-9-]+)+$")
MAX_EMAIL_LENGTH = 254
HEX_DIGITS = set("0123456789abcdefABCDEF")
MULTILINE_CONTROLS = {"\n", "\t"}


# Field rules

def check_text(value):
    """Multi-line text: newlines and tabs are the only control characters allowed."""

    if not safe_string(value, MAX_TEXT_LENGTH, multiline=True):
        raise ValueError("invalid block text")

    return value


def check_label(value):
    """A single line: no control characters at all."""

    if not safe_string(value, MAX_LABEL_LENGTH, multiline=False):
        raise ValueError("invalid block label")

    return value


def check_email(value):
    """A bare address whose domain labels are valid host labels."""

    domain = value.rpartition("@")[2]
    if len(value) > MAX_EMAIL_LENGTH or not EMAIL_PATTERN.fullmatch(value) or not valid_hostname(domain):
        raise ValueError("invalid email")

    return value


def check_gov_url(value):

    host, _ = https_host(value)
    if host is None or not is_gov_host(host):
        raise ValueError("invalid block link")

    return value


def check_map_url(value):

    # A gov.lk link, or a Google Maps link
    host, path = https_host(value)
    google_maps = host == "maps.google.com" or (host == "www.google.com" and (path == "/maps" or path.startswith("/maps/")))
    if host is None or not (is_gov_host(host) or google_maps):
        raise ValueError("invalid map link")

    return value


BlockText = Annotated[StrictStr, AfterValidator(check_text)]
BlockLabel = Annotated[StrictStr, AfterValidator(check_label)]
Email = Annotated[StrictStr, AfterValidator(check_email)]
GovURL = Annotated[StrictStr, AfterValidator(check_gov_url)]
MapURL = Annotated[StrictStr, AfterValidator(check_map_url)]


# Models

class StrictBlockModel(BaseModel):

    model_config = ConfigDict(extra="forbid")


class TextBlock(StrictBlockModel):

    type: Literal["text"]
    text: BlockText


class Step(StrictBlockModel):

    title: BlockLabel | None = None
    text: BlockText


class StepsBlock(StrictBlockModel):

    type: Literal["steps"]
    title: BlockLabel | None = None
    items: list[Step] = Field(min_length=1, max_length=MAX_BLOCK_ITEMS)


class ChecklistItem(StrictBlockModel):

    text: BlockText
    required: StrictBool
    note: BlockText | None = None


class DocumentChecklistBlock(StrictBlockModel):

    type: Literal["document_checklist"]
    title: BlockLabel | None = None
    items: list[ChecklistItem] = Field(min_length=1, max_length=MAX_BLOCK_ITEMS)


class OfficeDetailsBlock(StrictBlockModel):

    type: Literal["office_details"]
    name: BlockLabel
    address: BlockText | None = None
    phone: BlockLabel | None = None
    email: Email | None = None
    hours: BlockText | None = None
    website: GovURL | None = None
    map_url: MapURL | None = None


class Download(StrictBlockModel):

    title: BlockLabel
    url: GovURL
    file_type: BlockLabel | None = None
    description: BlockText | None = None
    size: BlockLabel | None = None


class DownloadBlock(StrictBlockModel):

    type: Literal["download"]
    items: list[Download] = Field(min_length=1, max_length=MAX_BLOCK_ITEMS)


class Fee(StrictBlockModel):

    label: BlockLabel
    amount: BlockLabel
    currency: BlockLabel
    note: BlockText | None = None


class FeesBlock(StrictBlockModel):

    type: Literal["fees"]
    title: BlockLabel | None = None
    items: list[Fee] = Field(min_length=1, max_length=MAX_BLOCK_ITEMS)
    processing_time: BlockLabel | None = None


class ClarificationOption(StrictBlockModel):

    label: BlockLabel


class ClarificationBlock(StrictBlockModel):

    type: Literal["clarification"]
    question: BlockText
    options: list[ClarificationOption] = Field(min_length=MIN_CLARIFY_OPTIONS, max_length=MAX_CLARIFY_OPTIONS)


class NoticeBlock(StrictBlockModel):

    type: Literal["notice"]
    level: Literal["info", "important", "warning"]
    title: BlockLabel | None = None
    text: BlockText


class DraftField(StrictBlockModel):

    name: Annotated[StrictStr, Field(pattern=FIELD_NAME_PATTERN)]
    label: BlockLabel


class ApplicationDraftBlock(StrictBlockModel):
    """A saved draft the web app shows as a card; it holds labels only, and the values are loaded by the draft ID."""

    type: Literal["application_draft"]
    draft_id: Annotated[StrictStr, Field(pattern=DRAFT_ID_PATTERN)]
    title: BlockLabel
    fields: list[DraftField] = Field(min_length=1, max_length=MAX_BLOCK_ITEMS)


class FollowUpQuestionsBlock(StrictBlockModel):

    type: Literal["follow_up_questions"]
    items: list[BlockLabel] = Field(min_length=1, max_length=MAX_FOLLOW_UPS)


Block = Annotated[
    TextBlock
    | StepsBlock
    | DocumentChecklistBlock
    | OfficeDetailsBlock
    | DownloadBlock
    | FeesBlock
    | ClarificationBlock
    | NoticeBlock
    | FollowUpQuestionsBlock
    | ApplicationDraftBlock,
    Field(discriminator="type"),
]

Blocks = Annotated[list[Block], Field(min_length=1, max_length=MAX_BLOCKS)]

BLOCKS_ADAPTER = TypeAdapter(Blocks)


# Public functions

def answer_blocks(answer, intent=None, failure=None):
    """Checked blocks for an answer, or None when the plain answer is enough or a block is invalid."""

    # The builder is deterministic and makes no model call
    candidates = build_blocks(answer, intent=intent, failure=failure)
    if not candidates:
        return None

    try:
        blocks = BLOCKS_ADAPTER.validate_python(candidates)

    except ValidationError as error:
        # The answer is still complete; only the layout is dropped. Never log the text
        logger.warning("answer blocks dropped", extra={"errors": len(error.errors())})
        return None

    return blocks


def application_blocks(answer, options=None, card=None):
    """Blocks for an Application Agent reply: its text, the draft card and the choices; None when there is nothing to add or a block is invalid."""

    # The web app shows the blocks in place of the answer, so the text comes first
    candidates = [{"type": "text", "text": answer}]
    if card:
        candidates.append({"type": "application_draft", **card})
    if options and len(options) >= MIN_CLARIFY_OPTIONS:
        labels = []
        for option in options[:MAX_CLARIFY_OPTIONS]:
            labels.append({"label": option})
        candidates.append({"type": "clarification", "question": CHOICE_QUESTION, "options": labels})

    # Only the text: the plain answer is enough
    if len(candidates) == 1:
        return None

    try:
        blocks = BLOCKS_ADAPTER.validate_python(candidates)

    except ValidationError as error:
        # The answer is still complete; only the card and choices are dropped. Never log the text
        logger.warning("application blocks dropped", extra={"errors": len(error.errors())})
        return None

    return blocks


def saved_blocks(answer, application=None):
    """Blocks for a saved answer: its saved choices and draft card when it has them, else built from its text."""

    # The application part was saved with the answer; a turn without one is laid out from its text
    options, card = record_layout(application)
    if options or card:
        blocks = application_blocks(answer, options, card)
        return blocks

    blocks = answer_blocks(answer)

    return blocks


def go_json_size(content):
    """Bytes of content as Go's encoding/json writes it: <, > and & become 6-byte escapes, U+2028/9 too."""

    encoded = json.dumps(content, ensure_ascii=False, separators=(",", ":"))
    size = len(encoded.encode("utf-8"))

    # Each escaped character grows from its UTF-8 length to six bytes
    for character in encoded:
        if character in "<>&":
            size += 5
        elif character in "  ":
            size += 3

    return size


# Helper functions

def safe_string(value, max_length, multiline):

    # Nonblank and within the limit, counted in characters like Go counts runes
    if is_blank(value) or len(value) > max_length:
        return False

    # No control characters (newline and tab only in text) and no lone surrogates
    for character in value:
        category = unicodedata.category(character)
        if category == "Cs":
            return False
        if category == "Cc" and not (multiline and character in MULTILINE_CONTROLS):
            return False

    safe = not has_html_tag(value)

    return safe


def is_blank(value):

    # Only whitespace and zero-width characters
    for character in value:
        if not character.isspace() and character not in ZERO_WIDTH:
            return False

    return True


def has_html_tag(value):

    # "<" followed by a letter, "/", "!" or "?" starts an HTML tag or comment
    for index in range(len(value) - 1):
        following = value[index + 1]
        if value[index] == "<" and (following.isascii() and following.isalpha() or following in "/!?"):
            return True

    return False


def https_host(value):
    """The lowercase host and raw path of an https link, or (None, None). Reads the raw text like Go does."""

    if len(value) <= len(HTTPS_PREFIX) or len(value) > MAX_URL_LENGTH or value[:8].lower() != HTTPS_PREFIX:
        return None, None

    # Printable ASCII without spaces or backslashes, and every percent escape complete
    for index, character in enumerate(value):
        if ord(character) <= 32 or ord(character) >= 127 or character == "\\":
            return None, None
        if character == "%" and not (value[index + 1:index + 2] in HEX_DIGITS and value[index + 2:index + 3] in HEX_DIGITS):
            return None, None

    # The authority is a bare host name: no userinfo, port, brackets or escapes
    rest = value[8:]
    end = len(rest)
    for index, character in enumerate(rest):
        if character in "/?#":
            end = index
            break

    host = rest[:end].lower()
    if not valid_hostname(host):
        return None, None

    # The path ends at the query or fragment
    path = rest[end:]
    for index, character in enumerate(path):
        if character in "?#":
            path = path[:index]
            break

    # Browsers resolve "." and ".." segments away, so they could leave /maps or a checked path
    if has_dot_segment(path):
        return None, None

    return host, path


def valid_hostname(host):
    """Dot-separated labels of 1-63 letters, digits or hyphens, not starting or ending with a hyphen."""

    for label in host.split("."):
        if not 1 <= len(label) <= MAX_HOST_LABEL_LENGTH or label.startswith("-") or label.endswith("-"):
            return False
        if not set(label) <= LABEL_CHARACTERS:
            return False

    return True


def has_dot_segment(path):

    # Also written as %2e in any case
    path = path.lower().replace("%2e", ".")
    dot = "/./" in path or "/../" in path or path.endswith(("/.", "/.."))

    return dot


def is_gov_host(host):

    # Exact suffix match on the host, never a substring of the whole link
    gov = host == "gov.lk" or host.endswith(".gov.lk")

    return gov
