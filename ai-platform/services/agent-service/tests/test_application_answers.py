"""Tests for the Application Agent's answer reading, prompts and model-reply parsing."""

import pytest
from application_fakes import make_provider, make_service

from app.agents.application_agent.answers import (
    check_value,
    parse_answer_reply,
    read_answer,
)
from app.agents.application_agent.prompts import (
    ModelReplyError,
    build_answer_messages,
    build_service_messages,
    read_json_object,
)
from app.agents.application_agent.schemas import FormField

EMAIL = "a.citizen@example.test"


def make_field(name, field_type, label=None):

    field = FormField(name=name, label=label or name, type=field_type, required=True, source="citizen_input")

    return field


# check_value: email

def test_email_is_found_in_a_sentence():

    assert check_value("email", f"my email is {EMAIL}") == EMAIL


def test_two_different_emails_are_unclear():

    assert check_value("email", f"{EMAIL} or b.citizen@example.test") is None


def test_same_email_twice_in_different_case_gives_the_first():

    assert check_value("email", f"{EMAIL} and {EMAIL.upper()}") == EMAIL


def test_email_longer_than_254_characters_is_refused():

    long_email = "a" * 250 + "@example.test"

    assert check_value("email", long_email) is None


# check_value: phone

def test_phone_is_normalised():

    assert check_value("phone", "call +94 77 123 4567") == "+94771234567"


def test_short_phone_is_refused():

    assert check_value("phone", "12345678") is None


def test_two_different_phones_are_unclear():

    assert check_value("phone", "0771234567 or 0711234567") is None


# check_value: date

@pytest.mark.parametrize(
    "text, expected",
    [
        ("1990-05-17", "1990-05-17"),
        ("17/05/1990", "1990-05-17"),
        ("31/02/1990", None),
        ("1990-05-17 or 17.05.1990", "1990-05-17"),
        ("1990-05-17 or 1991-06-18", None),
    ],
)
def test_date_is_read_and_normalised(text, expected):

    assert check_value("date", text) == expected


# check_value: string

def test_string_spaces_are_collapsed():

    assert check_value("string", "  Test   Citizen ") == "Test Citizen"


def test_blank_string_is_refused():

    assert check_value("string", "     ") is None


def test_string_of_201_characters_is_refused():

    assert check_value("string", "a" * 201) is None


# read_answer

def test_one_email_field_is_read_without_a_model_call():

    provider = make_provider(fail=True)

    answers = read_answer(f"my email is {EMAIL}", [make_field("email", "email")], provider, lambda: 20)

    assert answers == {"email": EMAIL}
    assert provider.chat_model.received == []


def test_one_string_field_calls_the_model_once():

    provider = make_provider(['{"full_name": "Test Citizen"}'])

    answers = read_answer("I am Test Citizen", [make_field("full_name", "string")], provider, lambda: 20)

    assert answers == {"full_name": "Test Citizen"}
    assert len(provider.chat_model.received) == 1


def test_phone_and_email_together_are_read_without_a_model_call():

    # The privacy mask hides both from the model, so code must read them
    provider = make_provider(fail=True)
    fields = [make_field("mobile", "phone"), make_field("email", "email")]

    answers = read_answer(f"1.0771234567\n2.{EMAIL}", fields, provider, lambda: 20)

    assert answers == {"mobile": "0771234567", "email": EMAIL}
    assert provider.chat_model.received == []


def test_only_free_text_fields_go_to_the_model():

    provider = make_provider(['{"district": "Testville"}'])
    fields = [make_field("mobile", "phone"), make_field("district", "string")]

    answers = read_answer("0771234567 and Testville", fields, provider, lambda: 20)

    assert answers == {"mobile": "0771234567", "district": "Testville"}
    asked = provider.chat_model.received[0][-1].content
    assert '"district"' in asked
    assert '"mobile"' not in asked


def test_masked_phone_in_a_text_field_is_read_from_the_message():

    # A form that types the mobile number as plain text: the model only names the field
    provider = make_provider(['{"province": "Central Province", "mobile_number": "[PHONE]"}'])
    fields = [make_field("province", "string"), make_field("mobile_number", "string")]

    answers = read_answer("Central Province,0771234567", fields, provider, lambda: 20)

    assert answers == {"province": "Central Province", "mobile_number": "0771234567"}


def test_masked_email_in_a_text_field_is_read_from_the_message():

    reply = '{"contact": "[email]"}'
    answers = parse_answer_reply(reply, [make_field("contact", "string")], f"reach me at {EMAIL}")

    assert answers == {"contact": EMAIL}


def test_placeholder_without_a_clear_value_is_dropped():

    reply = '{"mobile_number": "[PHONE]"}'
    answers = parse_answer_reply(reply, [make_field("mobile_number", "string")], "0771234567 or 0712345678")

    assert answers == {}


def test_numbered_email_line_drops_the_number():

    assert check_value("email", f"1.0771234567\n2.{EMAIL}") == EMAIL
    assert check_value("email", f"2) {EMAIL}") == EMAIL


def test_two_fields_of_one_type_go_to_the_model():

    provider = make_provider(['{"mobile": "0771234567", "landline": "0112345678"}'])
    fields = [make_field("mobile", "phone"), make_field("landline", "phone")]

    answers = read_answer("0771234567 and 0112345678", fields, provider, lambda: 20)

    assert answers == {"mobile": "0771234567", "landline": "0112345678"}
    assert len(provider.chat_model.received) == 1


# parse_answer_reply

def test_unknown_key_in_the_reply_raises():

    with pytest.raises(ModelReplyError):
        parse_answer_reply('{"other": "x"}', [make_field("full_name", "string")], "x")


def test_value_not_in_the_message_is_dropped():

    answers = parse_answer_reply('{"full_name": "Invented Name"}', [make_field("full_name", "string")], "hello")

    assert answers == {}


def test_non_string_value_is_skipped():

    answers = parse_answer_reply('{"full_name": 42}', [make_field("full_name", "string")], "42")

    assert answers == {}


def test_date_value_is_normalised_and_needs_its_year_in_the_message():

    fields = [make_field("date_of_birth", "date")]

    kept = parse_answer_reply('{"date_of_birth": "17/05/1990"}', fields, "born 17 May 1990")
    dropped = parse_answer_reply('{"date_of_birth": "17/05/1990"}', fields, "born in May")

    assert kept == {"date_of_birth": "1990-05-17"}
    assert dropped == {}


def test_json_null_value_is_skipped():

    assert parse_answer_reply('{"full_name": null}', [make_field("full_name", "string")], "hello") == {}


@pytest.mark.xfail(strict=True, reason="WP2 finding: the text 'null' is kept as a value when the message holds it (answers.py parse_answer_reply)")
def test_null_text_value_is_skipped():

    assert parse_answer_reply('{"full_name": "null"}', [make_field("full_name", "string")], "null") == {}


# Prompts

def test_answer_messages_hold_names_labels_and_types_but_no_values():

    fields = [make_field("email", "email", label="email address words")]

    messages = build_answer_messages("hello", fields)

    text = messages[1].content
    assert '"name": "email"' in text
    assert '"label": "email address words"' in text
    assert '"type": "email"' in text
    assert '"value"' not in text


def test_service_messages_hold_ids_and_titles_but_no_form_id():

    service = make_service(form_id="private_form_id")

    messages = build_service_messages("I want a TIN", [service])

    text = messages[1].content
    assert service.service_id in text
    assert service.title in text
    assert "private_form_id" not in text


def test_json_in_a_fence_is_read():

    assert read_json_object('```json\n{"a": "b"}\n```') == {"a": "b"}


@pytest.mark.parametrize("reply", ["no json", "{bad", "[1]"])
def test_bad_json_raises(reply):

    with pytest.raises(ModelReplyError):
        read_json_object(reply)
