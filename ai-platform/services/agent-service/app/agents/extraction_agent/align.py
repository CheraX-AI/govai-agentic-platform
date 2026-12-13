"""Asks the model, once and text only, which leftover OCR lines hold the still-missing fields."""

import re

from langsmith import tracing_context

from app.agents.extraction_agent.prompts import build_align_messages, build_trace_config
from app.agents.extraction_agent.schemas import MAX_OCR_TEXT_LENGTH
from app.agents.json_reply import ModelReplyError, read_json_object
from app.llm.provider import invoke_llm_in_time

MAX_ALIGN_LINES = 80


# Public functions

def align_fields(provider, document_type, specs, lines, seconds_left):
    """Raw texts by field name for the specs the model found in the lines; may be empty.

    Raises LLMError or ModelReplyError.
    """

    # Nothing to ask without fields or lines
    if not specs or not lines:
        return {}

    # Keep the first lines only
    lines = lines[:MAX_ALIGN_LINES]

    # Build the messages
    messages = build_align_messages(document_type, specs, lines)

    # Ask once with tracing off, so document text never reaches LangSmith
    with tracing_context(enabled=False):
        reply = invoke_llm_in_time(provider, messages, seconds_left, config=build_trace_config("align"))

    # Keep only values that really appear in the lines
    values = parse_align_reply(reply, specs, lines)

    return values


def parse_align_reply(reply, specs, lines):
    """Keep only requested names whose value is a string that appears in the OCR lines."""

    # Read the JSON object
    data = read_json_object(reply)

    # Reject keys the prompt did not ask for
    names = []
    for spec in specs:
        names.append(spec.name)
    for key in data:
        if key not in names:
            raise ModelReplyError("The model returned an unknown field")

    # Keep text values the lines contain; the model cannot invent a value
    values = {}
    for name in names:
        raw = data.get(name)
        if not isinstance(raw, str):
            continue

        raw = " ".join(raw.split())
        if not raw or len(raw) > MAX_OCR_TEXT_LENGTH:
            continue

        if appears_in(raw, lines):
            values[name] = raw

    return values


def appears_in(value, lines):
    """True when the value, case and whitespace folded, is inside one line or the lines joined with ", "."""

    # The value must sit on token boundaries, so "M" never matches inside "TEMPLE"
    pattern = re.compile(r"(?<![0-9a-z])" + re.escape(fold(value)) + r"(?![0-9a-z])")

    # Inside a single line
    for line in lines:
        if pattern.search(fold(line)):
            return True

    # Inside the lines joined, as an address spans lines
    found = pattern.search(fold(", ".join(lines))) is not None

    return found


# Helper functions

def fold(text):

    # Fold whitespace and case for comparison
    folded = " ".join(text.split()).casefold()

    return folded
