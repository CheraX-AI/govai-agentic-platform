"""Reads the citizen's answer to pending form fields: code parsers first, one small model call only for free text or several fields."""

import datetime
import re

from app.agents.application_agent.prompts import (
    build_answer_messages,
    build_trace_config,
    read_json_object,
    ModelReplyError,
)
from app.llm.provider import invoke_llm_in_time

EMAIL_PATTERN = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}")
# TODO: use the phone and date formats from contract C3 once frozen
PHONE_PATTERN = re.compile(r"\+?\d[\d -]{7,18}\d")
ISO_DATE_PATTERN = re.compile(r"\b(\d{4})-(\d{2})-(\d{2})\b")
DAY_FIRST_DATE_PATTERN = re.compile(r"\b(\d{1,2})[/.-](\d{1,2})[/.-](\d{4})\b")
MAX_EMAIL_LENGTH = 254
MIN_PHONE_DIGITS = 9
MAX_PHONE_DIGITS = 15
MAX_STRING_LENGTH = 200
CODE_PARSED_TYPES = ("email", "date", "phone")


# Public functions

def read_answer(message, fields, provider, seconds_left):
    """The values the message gives for the fields, by name; may be empty. Raises LLMError or ModelReplyError."""

    # One email, date or phone field is read by code, with no model call
    if len(fields) == 1 and fields[0].type in CODE_PARSED_TYPES:
        field = fields[0]
        value = check_value(field.type, message)
        answers = {field.name: value} if value is not None else {}
        return answers

    # Free text or several fields: one small model call
    messages = build_answer_messages(message, fields)
    reply = invoke_llm_in_time(provider, messages, seconds_left, config=build_trace_config("read_answer"))

    answers = parse_answer_reply(reply, fields, message)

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

def parse_email(text):

    # Exactly one distinct address, or the answer is unclear
    matches = EMAIL_PATTERN.findall(text)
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
