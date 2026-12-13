"""Tests for app/agents/extraction_agent/normalize.py: deterministic value normalizers."""

import pytest
from extraction_fakes import OLD_NIC, TODAY

from app.agents.extraction_agent.normalize import (
    clean_text,
    normalize_code,
    normalize_gender,
    normalize_name,
    normalize_place,
    normalize_value,
    parse_date,
    split_address,
    to_confidence,
)


def test_clean_text_trims_and_collapses():

    assert clean_text("  : TEST   CITIZEN ,", 50) == "TEST CITIZEN"
    assert clean_text("TEST\x00\x07CITIZEN", 50) == "TEST CITIZEN"
    assert clean_text("TEST CITIZEN", 5) is None


def test_name_title_cases_capitals():

    assert normalize_name("TEST CITIZEN SAMPLE") == "Test Citizen Sample"
    assert normalize_name("A.B. SAMPLE") == "A.B. Sample"
    assert normalize_name("O'NEIL") == "O'Neil"


def test_name_keeps_mixed_case():

    assert normalize_name("McSample Test") == "McSample Test"


@pytest.mark.parametrize("text", ["TEST 123", "TEST@CITIZEN", "A"])
def test_name_rejects_digits_and_symbols(text):

    assert normalize_name(text) is None


def test_place_allows_digits():

    assert normalize_place("COLOMBO 05") == "Colombo 05"


@pytest.mark.parametrize("text", ["M", "male", " Male "])
def test_gender_male(text):

    assert normalize_gender(text) == "male"


@pytest.mark.parametrize("text", ["F", "FEMALE"])
def test_gender_female(text):

    assert normalize_gender(text) == "female"


@pytest.mark.parametrize("text", ["X", "unknown", ""])
def test_gender_unknown(text):

    assert normalize_gender(text) is None


@pytest.mark.parametrize("text", [
    "1990-05-16", "1990/5/16", "16/05/1990", "16.05.1990", "16-05-1990",
    "16 May 1990", "16th MAY 1990", "May 16, 1990", "1990 May 16", "16-MAY-1990",
])
def test_dates_to_iso(text):

    assert parse_date(text, TODAY) == "1990-05-16"


def test_day_first_is_never_month_first():

    assert parse_date("05/06/1990", TODAY) == "1990-06-05"


@pytest.mark.parametrize("text", ["31/02/1990", "16/05/90", "16/05/1899", "16 Mai 1990", "14/12/2026", "soon"])
def test_invalid_dates(text):

    assert parse_date(text, TODAY) is None


def test_code_normalization():

    assert normalize_code(" ab 12/34 ") == "AB12/34"
    assert normalize_code("ABC") is None


def test_split_address_joins_house_number():

    address = split_address("NO 12, TEMPLE ROAD, TESTVILLE")

    assert address.line_1 == "No 12, Temple Road"
    assert address.line_2 == "Testville"


def test_split_address_without_house_number():

    address = split_address("Temple Road\nTestville\nSample District")

    assert address.line_1 == "Temple Road"
    assert address.line_2 == "Testville, Sample District"


def test_split_address_single_part():

    address = split_address("TESTVILLE")

    assert address.line_1 == "Testville"
    assert address.line_2 is None


def test_split_address_rejects_bad_characters():

    assert split_address("NO 12 {TEMPLE}") is None
    assert split_address("") is None


def test_to_confidence_bands():

    assert to_confidence(None) == "medium"
    assert to_confidence(0.95) == "high"
    assert to_confidence(0.7) == "medium"
    assert to_confidence(0.2) == "low"


def test_normalize_value_dispatch():

    assert normalize_value("nic", "901370000v", TODAY) == OLD_NIC
    assert normalize_value("gender", "F", TODAY) == "female"

    with pytest.raises(ValueError):
        normalize_value("address", "x", TODAY)

    with pytest.raises(ValueError):
        normalize_value("other", "x", TODAY)


def test_normalizers_never_raise_on_non_text():

    for value in (None, 123):
        assert normalize_name(value) is None
        assert normalize_place(value) is None
        assert normalize_gender(value) is None
        assert parse_date(value, TODAY) is None
        assert normalize_code(value) is None
        assert split_address(value) is None
        assert normalize_value("nic", value, TODAY) is None


@pytest.mark.parametrize("text", ["199000000000", "199036700000", "199050000000"])
def test_nic_with_impossible_day_code_is_rejected(text):

    assert normalize_value("nic", text, TODAY) is None


def test_non_ascii_digit_date_is_rejected():

    assert parse_date("\u0661\u0666/05/1990", TODAY) is None
