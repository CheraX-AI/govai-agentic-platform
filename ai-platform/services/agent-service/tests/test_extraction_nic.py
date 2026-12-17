"""Tests for app/agents/extraction_agent/nic.py: NIC format and birth cross-checks."""

import pytest
from extraction_fakes import NEW_NIC, NEW_NIC_FEMALE, OLD_NIC

from app.agents.extraction_agent.nic import (
    nic_birth_parts,
    nic_matches_birth_date,
    nic_matches_gender,
    normalize_nic,
)


def test_normalize_new_nic_removes_spaces():

    nic = normalize_nic("1990 1370 0000")

    assert nic.number == NEW_NIC
    assert nic.format == "new"


def test_normalize_old_nic_uppercases_suffix():

    nic = normalize_nic("901370000v")

    assert nic.number == OLD_NIC
    assert nic.format == "old"
    assert normalize_nic("90137-0000-x").number == "901370000X"


@pytest.mark.parametrize("text", ["90137000V", "9013700000", "1990137O0000", "901370000A", "", None])
def test_normalize_nic_rejects_wrong_shapes(text):

    assert normalize_nic(text) is None


def test_birth_parts_new_male():

    parts = nic_birth_parts(NEW_NIC)

    assert parts.year_text == "1990"
    assert parts.month == 5
    assert parts.day == 16
    assert parts.gender == "male"


def test_birth_parts_female_subtracts_500():

    parts = nic_birth_parts(NEW_NIC_FEMALE)

    assert (parts.month, parts.day) == (5, 16)
    assert parts.gender == "female"


def test_birth_parts_old_has_two_year_digits():

    parts = nic_birth_parts(OLD_NIC)

    assert parts.year_text == "90"


def test_day_code_60_is_february_29():

    parts = nic_birth_parts("200006000000")

    assert (parts.month, parts.day) == (2, 29)


@pytest.mark.parametrize("number", ["199000000000", "199036700000", "199050000000", "199086700000"])
def test_impossible_day_codes(number):

    assert nic_birth_parts(number) is None


def test_matches_birth_date():

    assert nic_matches_birth_date(NEW_NIC, "1990-05-16") is True
    assert nic_matches_birth_date(NEW_NIC, "1990-05-17") is False
    assert nic_matches_birth_date(NEW_NIC, "1991-05-16") is False
    assert nic_matches_birth_date(OLD_NIC, "1990-05-16") is True
    assert nic_matches_birth_date(NEW_NIC, "not-a-date") is False


def test_matches_gender():

    assert nic_matches_gender(NEW_NIC, "male") is True
    assert nic_matches_gender(NEW_NIC, "female") is False
    assert nic_matches_gender(NEW_NIC_FEMALE, "female") is True


def test_full_width_nic_is_folded_to_ascii():

    nic = normalize_nic("\uff11\uff19\uff19\uff10\uff11\uff13\uff17\uff10\uff10\uff10\uff10\uff10")

    assert nic.number == NEW_NIC


def test_non_ascii_digits_are_rejected():

    assert normalize_nic("\u0661\u0669\u0669\u0660\u0661\u0663\u0667\u0660\u0660\u0660\u0660\u0660") is None
