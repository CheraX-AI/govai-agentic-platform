"""Conversation context models and the rules that merge each message's update into it."""

import json
import re
from typing import Literal, get_args

from govai_privacy import mask_text
from pydantic import BaseModel, ConfigDict, ValidationError, field_validator

# What the citizen wants; a fixed list, so later agents can route on it
UserIntent = Literal[
    "general_information",
    "eligibility",
    "required_documents",
    "fees",
    "procedure",
    "application_status",
    "appointment",
    "other",
]

MAX_SERVICE_LENGTH = 100
MAX_TASK_DETAILS = 6
MAX_DETAIL_VALUE_LENGTH = 100

# The summary's size in the stored context JSON (UTF-8). With every other field at its largest the
# context stays under the 8192 bytes conversation_turns.context_ciphertext holds, even in Sinhala or Tamil
MAX_SUMMARY_BYTES = 3000

# Task detail keys: short snake_case names such as applicant_type
DETAIL_KEY_PATTERN = re.compile(r"^[a-z][a-z0-9_]{0,39}$")

# Key words that name personal details, which the context must never keep
PERSONAL_KEY_WORDS = {"name", "nic", "phone", "mobile", "email", "address", "birth", "dob"}

# Values that look like personal details: an email address, or a run of 5 or more digits (NIC, phone, account)
PERSONAL_VALUE_PATTERN = re.compile(r"@|\d{5,}")

# A run of 5 or more digits inside free text (NIC, phone, account); email addresses are found word by word
DIGIT_RUN_PATTERN = re.compile(r"\d{5,}")
REMOVED_TEXT = "[removed]"

# The longest rewritten search query, far below the knowledge service's 1000 characters
MAX_SEARCH_QUERY_LENGTH = 200

# The longest previous question sent to the extractor
MAX_PREVIOUS_QUESTION_LENGTH = 200

# A turn ID: a lowercase UUID, as the conversation store creates them
TURN_ID_PATTERN = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")


# Models

class ContextFields(BaseModel):
    """The fields a context and an update share, cleaned the same way."""

    model_config = ConfigDict(frozen=True)

    active_service: str | None = None
    user_intent: UserIntent | None = None
    task_context: dict[str, str] = {}

    @field_validator("active_service", mode="before")
    @classmethod
    def clean_service(cls, value):

        cleaned = clean_text(value, MAX_SERVICE_LENGTH)

        return cleaned

    @field_validator("user_intent", mode="before")
    @classmethod
    def known_intent(cls, value):

        # An intent outside the list counts as not given, so one bad field does not drop the rest
        intent = value if value in get_args(UserIntent) else None

        return intent

    @field_validator("task_context", mode="before")
    @classmethod
    def clean_task_context(cls, value):

        details = clean_details(value)

        return details


class ConversationContext(ContextFields):
    """What the conversation is about, kept between turns and stored with each completed turn."""

    # Older turns that left memory, in short; never set by a context update
    conversation_summary: str | None = None

    # The newest turn the summary covers; a restore takes only the turns after it
    summarized_through_turn_id: str | None = None

    @field_validator("conversation_summary", mode="before")
    @classmethod
    def clean_conversation_summary(cls, value):

        summary = clean_summary(value)

        return summary

    @field_validator("summarized_through_turn_id", mode="before")
    @classmethod
    def known_turn_id(cls, value):

        # Anything but a turn ID counts as none, so a restore never queries with a bad ID
        turn_id = value if isinstance(value, str) and TURN_ID_PATTERN.match(value) else None

        return turn_id

    def is_empty(self):

        empty = (
            self.active_service is None
            and self.user_intent is None
            and not self.task_context
            and self.conversation_summary is None
        )

        return empty


class ContextUpdate(ContextFields):
    """What the citizen's newest message says; None or empty means the message did not say it."""

    # The citizen left the current service for an unrelated question, or asked to start over
    new_topic: bool = False

    # The newest message rewritten as a standalone search; used by this run only, never stored
    search_query: str | None = None

    @field_validator("search_query", mode="before")
    @classmethod
    def clean_search_query(cls, value):

        query = redact_text(value, MAX_SEARCH_QUERY_LENGTH)

        return query


# Public functions

def apply_update(previous, update):
    """The context after the newest message: a new topic or service starts fresh, corrections replace."""

    # A new topic forgets everything before it
    base = ConversationContext() if update.new_topic else previous

    # Another service makes the earlier task details wrong, so they are dropped
    service_changed = update.active_service is not None and not same_service(update.active_service, base.active_service)
    details = {} if service_changed else dict(base.task_context)

    # A corrected detail replaces the old value and becomes the newest
    for key, value in update.task_context.items():
        details.pop(key, None)
        details[key] = value

    # The summary is the conversation's history, not its topic, so it is kept even on a new topic
    context = ConversationContext(
        active_service=update.active_service or base.active_service,
        user_intent=update.user_intent or base.user_intent,
        task_context=newest_details(details),
        conversation_summary=previous.conversation_summary,
        summarized_through_turn_id=previous.summarized_through_turn_id,
    )

    return context


def with_summary(context, summary, through_turn_id):
    """The context with a new summary that covers the turns up to through_turn_id."""

    values = context.model_dump()
    values["conversation_summary"] = summary
    values["summarized_through_turn_id"] = through_turn_id
    updated = ConversationContext.model_validate(values)

    return updated


def load_context(value):
    """A ConversationContext from a context, its dict, or None; anything missing or invalid gives an empty one."""

    if not value:
        return ConversationContext()

    try:
        context = ConversationContext.model_validate(value)
    except ValidationError:
        return ConversationContext()

    return context


def redact_text(value, max_length):
    """Text single-spaced, without emails or long digit runs, and shortened; None when blank or not text."""

    # Anything but text counts as not given, so one bad field does not drop the rest
    if not isinstance(value, str):
        return None

    # Personal details are removed, not replaced, so a search gets no placeholder words
    text = remove_personal_text(value, " ")
    cleaned = clean_text(text, max_length)

    return cleaned


# Helper functions

def remove_personal_text(text, replacement):
    """The text single-spaced, with each email address and each run of 5 or more digits replaced."""

    # Word by word, in linear time: a regex that searches back for where an address starts can take quadratic time
    # Apply the shared identifier policy before the older conservative context rule.
    # Preserve that rule's replacement contract for stored summaries and searches.
    text = mask_text(text)
    words = []
    for word in text.split():

        # A word with an @ between other characters is an email address, so the whole word goes
        if "@" in word[1:-1] or "[EMAIL]" in word:
            words.append(replacement)
            continue

        for placeholder in ("[NIC]", "[PASSPORT]", "[PHONE]"):
            word = word.replace(placeholder, replacement)
        words.append(DIGIT_RUN_PATTERN.sub(replacement, word))

    cleaned = " ".join(words)

    return cleaned


def clean_text(value, max_length):

    # Single-spaced and shortened; blank text counts as not given
    if value is None:
        return None

    text = " ".join(str(value).split())[:max_length]
    cleaned = text or None

    return cleaned


def clean_summary(value):
    """The summary single-spaced, without emails or long digit runs, and short enough to store; None when blank."""

    if value is None:
        return None

    text = remove_personal_text(str(value), REMOVED_TEXT)

    # Shorten until its JSON form fits, as a long summary would make the answer impossible to save
    while len(json.dumps(text, ensure_ascii=False).encode("utf-8")) > MAX_SUMMARY_BYTES:
        text = text[:len(text) * 9 // 10]

    summary = text.strip() or None

    return summary


def clean_details(value):

    # Keep only short, well-named details that hold no personal information
    if not isinstance(value, dict):
        return {}

    details = {}
    for key, detail in value.items():
        key = str(key).strip().lower()
        text = clean_text(detail, MAX_DETAIL_VALUE_LENGTH)
        if text is None or not DETAIL_KEY_PATTERN.match(key):
            continue
        if is_personal(key, text):
            continue
        details[key] = text

    details = newest_details(details)

    return details


def is_personal(key, value):

    # A key word such as "name" or "phone", or a value such as an email or an ID number
    personal = bool(PERSONAL_KEY_WORDS.intersection(key.split("_"))) or bool(PERSONAL_VALUE_PATTERN.search(value))

    return personal


def newest_details(details):

    # The last MAX_TASK_DETAILS details, newest last
    items = list(details.items())[-MAX_TASK_DETAILS:]
    newest = dict(items)

    return newest


def same_service(first, second):

    # Services compare without case or spacing differences
    same = second is not None and first.casefold() == second.casefold()

    return same
