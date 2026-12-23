"""Tests for the extraction agent's schemas, ports, and field/label mapping."""

import pytest
from extraction_fakes import FakeOcrEngine, make_image, make_nic_ocr, make_ocr
from pydantic import ValidationError

from app.agents.extraction_agent.fields import (
    BIRTH_CERTIFICATE_LABELS,
    NIC_LABELS,
    candidate_names,
    field_specs,
    label_key,
    map_labels,
)
from app.agents.extraction_agent.schemas import (
    JPEG_MAGIC,
    CandidateField,
    DocumentImage,
    ExtractionResult,
    OcrLine,
    RawValue,
)


def test_candidate_names_for_nic_expand_address():

    names = candidate_names("nic")

    assert names == ["nic_number", "full_name", "date_of_birth", "gender", "place_of_birth", "address_line_1", "address_line_2", "date_of_issue"]


def test_candidate_names_for_birth_certificate():

    names = candidate_names("birth_certificate")

    assert names == ["full_name", "date_of_birth", "gender", "place_of_birth", "father_full_name", "mother_full_name", "certificate_number", "registration_district", "date_of_registration"]


def test_unknown_document_type_is_rejected():

    with pytest.raises(ValueError):
        field_specs("passport")


def test_no_alias_maps_to_two_fields():

    for table in (NIC_LABELS, BIRTH_CERTIFICATE_LABELS):
        aliases = []
        for names in table.values():
            aliases.extend(names)

        assert len(aliases) == len(set(aliases))


def test_label_key_examples():

    assert label_key("Father's Name:") == "fathers name"
    assert label_key("D.O.B") == "d o b"
    assert label_key("NIC No.") == "nic no"


def test_map_labels_reads_colon_lines():

    match = map_labels("nic", make_nic_ocr())

    assert match.values["full_name"].text == "TEST CITIZEN SAMPLE"
    assert match.values["full_name"].side == "front"
    assert match.values["date_of_birth"].text == "16/05/1990"
    assert match.values["gender"].text == "M"
    assert match.values["nic_number"].text == "1990 1370 0000"
    assert match.values["date_of_issue"].text == "01.02.2020"
    assert match.values["date_of_issue"].side == "back"


def test_map_labels_reads_address_under_label():

    match = map_labels("nic", make_nic_ocr())

    assert match.values["address"].text == "NO 12, TEMPLE ROAD, TESTVILLE"
    assert match.values["address"].side == "back"


def test_map_labels_marks_used_lines():

    match = map_labels("nic", make_nic_ocr())

    assert sorted(match.used_lines) == [2, 3, 4, 5, 6, 7, 8, 9, 10]
    assert 0 not in match.used_lines
    assert 1 not in match.used_lines


def test_pairs_win_over_lines():

    ocr = make_ocr(front=("Name: LINE NAME",), pairs=(("Name", "PAIR NAME", "front"),))

    match = map_labels("nic", ocr)

    assert match.values["full_name"].text == "PAIR NAME"


def test_first_line_match_wins():

    ocr = make_ocr(front=("Name: FIRST NAME", "Name: SECOND NAME"))

    match = map_labels("nic", ocr)

    assert match.values["full_name"].text == "FIRST NAME"


def test_label_only_line_never_crosses_sides():

    ocr = make_ocr(front=("Address",), back=("NO 12",))

    match = map_labels("nic", ocr)

    assert "address" not in match.values


def test_label_line_without_value_is_skipped():

    ocr = make_ocr(front=("Name:",))

    match = map_labels("nic", ocr)

    assert "full_name" not in match.values


def test_birth_certificate_parent_labels():

    ocr = make_ocr(front=("Father's Name: SAMPLE FATHER", "Name of Mother: SAMPLE MOTHER"))

    match = map_labels("birth_certificate", ocr)

    assert match.values["father_full_name"].text == "SAMPLE FATHER"
    assert match.values["mother_full_name"].text == "SAMPLE MOTHER"


def test_long_address_is_cut_not_rejected():

    ocr = make_ocr(front=("Address", "A" * 200, "B" * 200, "C" * 200))

    match = map_labels("nic", ocr)

    assert len(match.values["address"].text) == 500


def test_document_image_checks_magic_bytes():

    with pytest.raises(ValidationError):
        DocumentImage(side="front", media_type="image/png", data=JPEG_MAGIC + b"x")


def test_values_are_hidden_from_repr():

    text = "TEST CITIZEN SAMPLE"
    shown = [
        repr(OcrLine(text=text, side="front")),
        repr(RawValue(text=text, side="front")),
        repr(CandidateField(value=text, origin="ocr_label")),
    ]

    for item in shown:
        assert text not in item


def test_empty_candidate_is_low_and_has_no_origin():

    candidate = CandidateField(value=None, confidence="high", origin="model")

    assert candidate.confidence == "low"
    assert candidate.origin is None


def test_value_without_origin_is_rejected():

    with pytest.raises(ValidationError):
        CandidateField(value="x y")


def test_result_rejects_nic_format_on_birth_certificate():

    with pytest.raises(ValidationError):
        ExtractionResult(document_type="birth_certificate", nic_format="new")


def test_result_rejects_duplicate_issues():

    with pytest.raises(ValidationError):
        ExtractionResult(document_type="nic", issues=["low_quality", "low_quality"])


def test_fake_ocr_engine_records_sides():

    result = make_nic_ocr()
    engine = FakeOcrEngine(result=result)

    returned = engine.read([make_image("front"), make_image("back")], lambda: 10)

    assert returned is result
    assert engine.calls == [["front", "back"]]


def test_duplicate_label_lines_are_consumed():

    ocr = make_ocr(front=("Name: FIRST SAMPLE", "Name", "SECOND SAMPLE"))

    match = map_labels("nic", ocr)

    assert match.values["full_name"].text == "FIRST SAMPLE"
    assert sorted(match.used_lines) == [0, 1, 2]


def test_label_after_numbering_is_read():

    ocr = make_ocr(front=("3. Name: TEST CITIZEN SAMPLE", "(4) Sex: M"))

    match = map_labels("nic", ocr)

    assert match.values["full_name"].text == "TEST CITIZEN SAMPLE"
    assert match.values["gender"].text == "M"


def test_label_after_ocr_noise_takes_the_next_line():

    ocr = make_ocr(front=("ae @ / Date of Birth", "16/05/1990"))

    match = map_labels("nic", ocr)

    assert match.values["date_of_birth"].text == "16/05/1990"


def test_value_on_the_label_line_without_a_colon():

    ocr = make_ocr(front=("NIC No. 1990 1370 0000", "Sex M", "Date of Birth 16.05.1990"))

    match = map_labels("nic", ocr)

    assert match.values["nic_number"].text == "1990 1370 0000"
    assert match.values["gender"].text == "M"
    assert match.values["date_of_birth"].text == "16.05.1990"


def test_short_noise_after_a_label_is_not_its_value():

    ocr = make_ocr(front=("Name ow", "TEST CITIZEN SAMPLE"))

    match = map_labels("nic", ocr)

    assert match.values["full_name"].text == "TEST CITIZEN SAMPLE"


def test_english_word_before_a_label_keeps_the_line_a_value():

    ocr = make_ocr(front=("Place of Birth", "Testville District", "District", "SAMPLE DISTRICT"))

    match = map_labels("birth_certificate", ocr)

    assert match.values["place_of_birth"].text == "Testville District"
    assert match.values["registration_district"].text == "SAMPLE DISTRICT"


def test_unknown_longer_label_is_not_the_short_one():

    ocr = make_ocr(front=("Name of the Registrar: SAMPLE REGISTRAR", "Name: SAMPLE CHILD"))

    match = map_labels("birth_certificate", ocr)

    assert match.values["full_name"].text == "SAMPLE CHILD"


def test_longest_label_wins():

    ocr = make_ocr(front=("Full Name of the Father: SAMPLE FATHER", "Name of the Mother", "SAMPLE MOTHER"))

    match = map_labels("birth_certificate", ocr)

    assert match.values["father_full_name"].text == "SAMPLE FATHER"
    assert match.values["mother_full_name"].text == "SAMPLE MOTHER"
    assert "full_name" not in match.values


def test_label_must_be_a_whole_word():

    ocr = make_ocr(front=("SUSSEX ROAD", "ADDRESSEE"))

    match = map_labels("nic", ocr)

    assert match.values == {}


def test_address_stops_at_a_label_with_a_value():

    ocr = make_ocr(back=("Address", "NO 12", "TEMPLE ROAD", "Date of Issue 01.02.2020"))

    match = map_labels("nic", ocr)

    assert match.values["address"].text == "NO 12, TEMPLE ROAD"
    assert match.values["date_of_issue"].text == "01.02.2020"
