"""Tests for app/agents/extraction_agent/patterns.py: NIC numbers found by shape and the values they encode."""

from extraction_fakes import NEW_NIC, NEW_NIC_FEMALE, OLD_NIC, TODAY, make_ocr

from app.agents.extraction_agent.patterns import find_nic_number, nic_birth_values


def lines_of(*texts):

    lines = make_ocr(front=texts).lines

    return lines


def test_finds_a_spaced_new_number_without_a_label():

    found = find_nic_number(lines_of("SYNTHETIC CARD", "xx 1990 1370 0000 yy"))

    number, line = found
    assert number == NEW_NIC
    assert line.side == "front"


def test_finds_an_old_number_with_v():

    found = find_nic_number(lines_of("No. 901370000v"))

    assert found[0] == OLD_NIC


def test_same_number_twice_is_one_number():

    found = find_nic_number(lines_of(NEW_NIC, "1990-1370-0000"))

    assert found[0] == NEW_NIC


def test_two_different_numbers_are_ambiguous():

    found = find_nic_number(lines_of(NEW_NIC, NEW_NIC_FEMALE))

    assert found is None


def test_impossible_day_code_is_not_a_nic():

    found = find_nic_number(lines_of("199036700000"))

    assert found is None


def test_digits_inside_a_longer_number_are_not_a_nic():

    found = find_nic_number(lines_of("12345199013700000", "ABC199013700000"))

    assert found is None


def test_dates_and_phone_numbers_are_not_a_nic():

    found = find_nic_number(lines_of("16/05/1990", "0771234567"))

    assert found is None


def test_new_number_gives_birth_date_and_gender():

    values = nic_birth_values(NEW_NIC, TODAY)

    assert values == {"date_of_birth": "1990-05-16", "gender": "male"}


def test_female_day_code_gives_female():

    values = nic_birth_values(NEW_NIC_FEMALE, TODAY)

    assert values == {"date_of_birth": "1990-05-16", "gender": "female"}


def test_old_number_is_born_in_the_1900s():

    values = nic_birth_values(OLD_NIC, TODAY)

    assert values["date_of_birth"] == "1990-05-16"


def test_february_29_in_a_common_year_gives_nothing():

    values = nic_birth_values("199006000000", TODAY)

    assert values == {}


def test_future_birth_date_gives_nothing():

    values = nic_birth_values("209913700000", TODAY)

    assert values == {}


def test_invalid_number_gives_nothing():

    assert nic_birth_values("12345", TODAY) == {}
