"""Builds candidate answer blocks from the final Markdown answer, without any model call."""

import re
import unicodedata

from app.agents.orchestrator.constants import (
    FAILURE_INVALID_QUESTION,
    FAILURE_SAFETY_RESTRICTION,
)
from app.intent.models import INTENT_CLARIFY

HEADING_PATTERN = re.compile(r"^#{1,6}\s+(.+)$")
NUMBERED_PATTERN = re.compile(r"^ {0,3}\d{1,3}[.)]\s+(.+)$")
BULLET_PATTERN = re.compile(r"^ {0,3}[-*+•]\s+(.+)$")
BOLD_LINE_PATTERN = re.compile(r"^(\*\*|__)(.+?)(\*\*|__):?$")
BOLD_LEAD_PATTERN = re.compile(r"^\*\*(.+?)\*\*\s*[:\-–]?\s*(.+)$")

# A line ending in ":" this short introduces the list under it

MAX_INTRO_LENGTH = 200

# Words that make a bulleted list a document checklist (English, Sinhala, Tamil)

CHECKLIST_WORDS = (
    "document",
    "required",
    "bring",
    "ලේඛන",
    "ලියකියවිලි",
    "අවශ්‍ය",
    "ஆவண",
    "தேவை",
)
OPTIONAL_WORDS = ("optional", "විකල්ප", "விருப்ப")

MIN_OPTIONS = 2
MAX_OPTIONS = 6

PROSE = "prose"
HEADING = "heading"
NUMBERED = "numbered"
BULLETS = "bullets"


# Public functions


def build_blocks(answer, intent=None, failure=None):
    """Candidate blocks (plain dicts) for an answer; [] when the plain answer is enough.

    Never produces fees, office details, downloads or follow-up questions: there is no verified
    data for them yet.
    """

    # Line breaks as "\n" and no control characters other than newline and tab

    text = clean_text(answer or "")
    if not text.strip():
        return []

    # A failure reply is advice, shown as a notice

    if failure is not None:
        blocks = [
            {"type": "notice", "level": notice_level(failure), "text": text.strip()}
        ]
        return blocks

    chunks = parse_chunks(text)
    if intent == INTENT_CLARIFY:
        blocks = clarification_blocks(chunks)
        return blocks

    blocks = layout_blocks(chunks)

    # One text block (or none) adds nothing to the plain answer

    structured = False
    for block in blocks:
        if block["type"] != "text":
            structured = True

    if not structured:
        return []

    return blocks


# Helper functions


def clean_text(text):

    # Unify line breaks, then drop control characters

    text = text.replace("\r\n", "\n").replace("\r", "\n")
    kept = []
    for character in text:
        if unicodedata.category(character) != "Cc" or character in "\n\t":
            kept.append(character)

    cleaned = "".join(kept)

    return cleaned


def notice_level(failure):

    # A refused request is a warning; advice on how to ask is information; anything else is
    # important

    if failure == FAILURE_SAFETY_RESTRICTION:
        return "warning"
    if failure == FAILURE_INVALID_QUESTION:
        return "info"

    return "important"


def parse_chunks(text):
    """Split Markdown into prose paragraphs, headings and lists, in order; each chunk keeps its raw
    lines.
    """

    chunks = []
    current = None
    blank_before = False

    for line in text.split("\n"):
        # A blank line ends a paragraph; a list may continue after it

        if not line.strip():
            if current is not None and current["kind"] == PROSE:
                current = None
            blank_before = True
            continue

        kind, content = classify(line)

        # An indented line under a list item belongs to that item

        if (
            current is not None
            and current["kind"] in (NUMBERED, BULLETS)
            and kind == PROSE
            and line.startswith("  ")
        ):
            current["items"][-1] += "\n" + line.strip()
            current["lines"].append(line)
            continue

        # Another item of the same list, even after a blank line

        if (
            current is not None
            and kind == current["kind"]
            and kind in (NUMBERED, BULLETS)
        ):
            current["items"].append(content)
            current["lines"].append(line)
            blank_before = False
            continue

        # A paragraph goes on until a blank line or another kind of line

        if (
            current is not None
            and kind == PROSE
            and current["kind"] == PROSE
            and not blank_before
        ):
            current["lines"].append(line)
            continue

        current = {
            "kind": kind,
            "lines": [line],
            "items": [content] if kind in (NUMBERED, BULLETS) else [],
            "text": content,
        }
        chunks.append(current)
        if kind == HEADING:
            current = None
        blank_before = False

    return chunks


def classify(line):

    heading = HEADING_PATTERN.match(line)
    if heading:
        return HEADING, heading.group(1).strip()

    numbered = NUMBERED_PATTERN.match(line)
    if numbered:
        return NUMBERED, numbered.group(1).strip()

    bullet = BULLET_PATTERN.match(line)
    if bullet:
        return BULLETS, bullet.group(1).strip()

    return PROSE, line.strip()


def layout_blocks(chunks):

    blocks = []
    pending = []
    index = 0

    while index < len(chunks):
        chunk = chunks[index]
        following = chunks[index + 1] if index + 1 < len(chunks) else None
        introduces_list = following is not None and following["kind"] in (
            NUMBERED,
            BULLETS,
        )

        # A heading, or the last line of a paragraph, that introduces a list becomes its title

        if chunk["kind"] == HEADING and introduces_list:
            title = title_of(chunk["text"])
            add_list(blocks, pending, following, title)
            index += 2
            continue

        if chunk["kind"] == PROSE and introduces_list and is_intro(chunk["lines"][-1]):
            if len(chunk["lines"]) > 1:
                pending.append("\n".join(chunk["lines"][:-1]))
            title = title_of(chunk["lines"][-1])
            add_list(blocks, pending, following, title)
            index += 2
            continue

        if chunk["kind"] in (NUMBERED, BULLETS):
            add_list(blocks, pending, chunk, None)
        else:
            pending.append("\n".join(chunk["lines"]))
        index += 1

    flush_text(blocks, pending)

    return blocks


def add_list(blocks, pending, chunk, title):

    # Numbered lists are steps; bulleted lists under a documents heading are a checklist

    if chunk["kind"] == NUMBERED:
        block = steps_block(chunk["items"], title)
    elif title is not None and is_checklist_title(title):
        block = checklist_block(chunk["items"], title)
    else:
        block = None

    # Any other list stays Markdown text, with its title line

    if block is None:
        if title is not None:
            pending.append(title + ":")
        pending.append("\n".join(chunk["lines"]))
        return

    flush_text(blocks, pending)
    blocks.append(block)


def flush_text(blocks, pending):

    # Consecutive prose, headings and plain lists form one text block, in order

    text = "\n\n".join(pending).strip()
    if text:
        blocks.append({"type": "text", "text": text})
    pending.clear()


def steps_block(items, title):

    steps = []
    for item in items:
        step = {"text": item}

        # "**Fill the form**: details" becomes a titled step

        lead = BOLD_LEAD_PATTERN.match(item)
        if lead:
            step = {
                "title": lead.group(1).strip().rstrip(":"),
                "text": lead.group(2).strip(),
            }

        steps.append(step)

    block = {"type": "steps", "items": steps}
    if title:
        block["title"] = title

    return block


def checklist_block(items, title):

    entries = []
    for item in items:
        required = not contains_any(item, OPTIONAL_WORDS)
        entries.append({"text": item, "required": required})

    block = {"type": "document_checklist", "title": title, "items": entries}

    return block


def clarification_blocks(chunks):
    """A clarification only when the reply asks a question and lists 2-6 options."""

    question_parts = []
    for index, chunk in enumerate(chunks):
        if chunk["kind"] not in (NUMBERED, BULLETS):
            question_parts.append(
                title_of(chunk["text"])
                if chunk["kind"] == HEADING
                else "\n".join(chunk["lines"])
            )
            continue

        # The first list holds the options

        if not question_parts or not MIN_OPTIONS <= len(chunk["items"]) <= MAX_OPTIONS:
            return []

        options = []
        for item in chunk["items"]:
            options.append({"label": strip_bold(item)})

        blocks = [
            {
                "type": "clarification",
                "question": "\n\n".join(question_parts).strip(),
                "options": options,
            }
        ]

        # Anything after the options stays as text

        rest = []
        for later in chunks[index + 1 :]:
            rest.append("\n".join(later["lines"]))
        flush_text(blocks, rest)

        return blocks

    return []


def is_intro(line):

    # "**Documents**", or a short line ending in ":"

    stripped = line.strip()
    intro = bool(BOLD_LINE_PATTERN.match(stripped)) or (
        stripped.endswith(":") and len(stripped) <= MAX_INTRO_LENGTH
    )

    return intro


def title_of(text):

    # Drop heading marks, surrounding bold and the trailing colon

    title = text.strip().lstrip("#").strip()
    title = strip_bold(title).rstrip(":").strip()
    title = strip_bold(title)

    return title or None


def strip_bold(text):

    bold = BOLD_LINE_PATTERN.match(text.strip())
    stripped = bold.group(2).strip() if bold else text.strip()

    return stripped


def is_checklist_title(title):

    checklist = contains_any(title, CHECKLIST_WORDS)

    return checklist


def contains_any(text, words):

    folded = text.casefold()
    for word in words:
        if word in folded:
            return True

    return False
