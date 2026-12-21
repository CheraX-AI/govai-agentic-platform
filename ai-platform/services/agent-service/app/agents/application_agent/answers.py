"""Reads the citizen's answer to pending form fields: code parsers for email, date and phone, one small model call for free text."""

import datetime
import re

from app.agents.application_agent.prompts import (
    ModelReplyError,
    build_answer_messages,
    build_trace_config,
    read_json_object,
)
from app.llm.provider import invoke_llm_in_time

EMAIL_PATTERN = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}")
LIST_NUMBER_PATTERN = re.compile(r"^\d{1,2}[.)](?=[A-Za-z])")
# TODO: use the phone and date formats from contract C3 once frozen
PHONE_PATTERN = re.compile(r"\+?\d[\d -]{7,18}\d")
ISO_DATE_PATTERN = re.compile(r"\b(\d{4})-(\d{2})-(\d{2})\b")
DAY_FIRST_DATE_PATTERN = re.compile(r"\b(\d{1,2})[/.-](\d{1,2})[/.-](\d{4})\b")
MAX_EMAIL_LENGTH = 254
MIN_PHONE_DIGITS = 9
MAX_PHONE_DIGITS = 15
MAX_STRING_LENGTH = 200
CODE_PARSED_TYPES = ("email", "date", "phone")

# The privacy mask shows the model these placeholders instead of the citizen's values; when the model
# puts one in a field, code reads the real value from the citizen's own message
MASKED_TYPES = {"[PHONE]": "phone", "[EMAIL]": "email"}


# Public functions

def read_answer(message, fields, provider, seconds_left):
    """The values the message gives for the fields, by name; may be empty. Raises LLMError or ModelReplyError."""

    # Email, date and phone fields are read by code from the citizen's own words. The privacy mask
    # turns them into [EMAIL], [DATE] or [PHONE] before any model call, so the model cannot give them.
    answers, rest = read_by_code(message, fields)
    if not rest:
        return answers

    # Free text: one small model call for the remaining fields only
    messages = build_answer_messages(message, rest)
    reply = invoke_llm_in_time(provider, messages, seconds_left, config=build_trace_config("read_answer"))

    answers.update(parse_answer_reply(reply, rest, message))

    return answers


def parse_answer_reply(reply, fields, message):
    """Read the model's reply; keep only valid values that appear in the citizen's message."""

    data = read_json_object(reply)

    names = set()
    for field in fields:
        names.add(field.name)

    # An extra key means the model did not follow the prompt
    for key in data:
        if key not in names:
            raise ModelReplyError("The model returned an unknown field")

    answers = {}
    for field in fields:
        raw = data.get(field.name)
        if not isinstance(raw, str):
            continue

        # A placeholder names the field a hidden phone or email answers; the value comes from the message
        masked = MASKED_TYPES.get(" ".join(raw.split()).upper())
        if masked is not None:
            value = check_value(masked, message)
            if value is not None:
                answers[field.name] = value
            continue

        value = check_value(field.type, raw)
        if value is None:
            continue

        # The model cannot invent a value the citizen did not write
        if not appears_in(message, value, field.type):
            continue

        answers[field.name] = value

    return answers


def check_value(field_type, text):
    """The text as a valid value of the field type, normalised; None when it is not one."""

    if field_type == "email":
        value = parse_email(text)
    elif field_type == "phone":
        value = parse_phone(text)
    elif field_type == "date":
        value = parse_date(text)
    else:
        value = clean_string(text)

    return value


# Helper functions

def read_by_code(message, fields):

    # Count the pending fields of each code-parsed type
    counts = {}
    for field in fields:
        counts[field.type] = counts.get(field.type, 0) + 1

    # A type asked once is read by code; two fields of one type, e.g. two phones, cannot be told apart
    # by code, so they go to the model like free text
    answers = {}
    rest = []
    for field in fields:
        if field.type not in CODE_PARSED_TYPES or counts[field.type] > 1:
            rest.append(field)
            continue

        value = check_value(field.type, message)
        if value is not None:
            answers[field.name] = value

    result = (answers, rest)

    return result


def parse_email(text):

    # "2.name@example.com" at the start of a line is a numbered answer, not part of the address
    matches = []
    for found in EMAIL_PATTERN.finditer(text):
        email = found.group()
        if found.start() == 0 or text[found.start() - 1] == "\n":
            email = LIST_NUMBER_PATTERN.sub("", email, count=1)
        matches.append(email)

    # Exactly one distinct address, or the answer is unclear
    distinct = set()
    for match in matches:
        distinct.add(match.casefold())
    if len(distinct) != 1:
        return None

    email = matches[0].strip()
    if len(email) > MAX_EMAIL_LENGTH:
        return None

    return email


def parse_phone(text):

    # Exactly one distinct number with a plausible digit count
    candidates = []
    for match in PHONE_PATTERN.finditer(text):
        number = match.group().replace(" ", "").replace("-", "")
        count = len(digits_of(number))
        if MIN_PHONE_DIGITS <= count <= MAX_PHONE_DIGITS and number not in candidates:
            candidates.append(number)
    if len(candidates) != 1:
        return None

    return candidates[0]


def parse_date(text):

    # Year-month-day and day-first matches; an impossible date is skipped
    found = set()
    for year, month, day in ISO_DATE_PATTERN.findall(text):
        try:
            found.add(datetime.date(int(year), int(month), int(day)))
        except ValueError:
            continue
    for day, month, year in DAY_FIRST_DATE_PATTERN.findall(text):
        try:
            found.add(datetime.date(int(year), int(month), int(day)))
        except ValueError:
            continue
    if len(found) != 1:
        return None

    date_text = found.pop().isoformat()

    return date_text


def clean_string(text):

    cleaned = " ".join(str(text).split())
    if 1 <= len(cleaned) <= MAX_STRING_LENGTH:
        return cleaned

    return None


def appears_in(message, value, field_type):

    # Phone: the digits must be in the message; date: its year; others: the text itself
    if field_type == "phone":
        found = digits_of(value) in digits_of(message)
    elif field_type == "date":
        found = value[:4] in message
    else:
        found = " ".join(value.split()).casefold() in " ".join(message.split()).casefold()

    return found


def digits_of(text):

    digits = ""
    for character in text:
        if character.isdigit():
            digits += character

    return digits
