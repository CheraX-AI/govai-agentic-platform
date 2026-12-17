"""Tests for app/agents/extraction_agent/agent.py: the extraction pipeline with a fake OCR engine and fake model."""

import json
import logging

import pytest
from application_fakes import make_provider
from extraction_fakes import (
    NEW_NIC,
    TODAY,
    FakeOcrEngine,
    make_image,
    make_nic_ocr,
    make_ocr,
)

from app.agents.extraction_agent.agent import ExtractionAgent, ExtractionInputError
from app.agents.extraction_agent.fields import candidate_names
from app.agents.extraction_agent.ports import OcrRejectedError, OcrUnavailableError

IMAGES = [make_image("front"), make_image("back")]


def seconds_left():

    return 30


def today():

    return TODAY


def run(ocr, provider=None, images=None, document_type="nic", left=seconds_left):

    agent = ExtractionAgent(FakeOcrEngine(result=ocr), provider=provider, today=today)
    result = agent.extract(document_type, images if images is not None else IMAGES, left)

    return result


def nic_front(**changes):

    lines = {
        "name": "Name: TEST CITIZEN SAMPLE",
        "dob": "Date of Birth: 16/05/1990",
        "sex": "Sex: M",
        "nic": "NIC No: 1990 1370 0000",
    }
    lines.update(changes)

    return tuple(lines.values())


def test_nic_happy_path_without_model():

    result = run(make_nic_ocr())

    assert result.fields["nic_number"].value == NEW_NIC
    assert result.fields["full_name"].value == "Test Citizen Sample"
    assert result.fields["date_of_birth"].value == "1990-05-16"
    assert result.fields["gender"].value == "male"
    assert result.fields["address_line_1"].value == "No 12, Temple Road"
    assert result.fields["address_line_2"].value == "Testville"
    assert result.fields["date_of_issue"].value == "2020-02-01"
    assert result.nic_format == "new"
    assert result.fields["full_name"].origin == "ocr_label"
    assert result.fields["full_name"].confidence == "high"
    assert result.issues == []


def test_every_candidate_name_is_present():

    result = run(make_nic_ocr())

    assert list(result.fields) == candidate_names("nic")
    assert result.fields["place_of_birth"].value is None


def test_birth_date_mismatch_lowers_confidence():

    result = run(make_ocr(front=nic_front(dob="Date of Birth: 16/05/1991")))

    assert "nic_birth_date_mismatch" in result.issues
    assert result.fields["nic_number"].confidence == "low"
    assert result.fields["date_of_birth"].confidence == "low"


def test_gender_mismatch():

    result = run(make_ocr(front=nic_front(sex="Sex: F")))

    assert "nic_gender_mismatch" in result.issues
    assert result.fields["gender"].confidence == "low"


def test_invalid_label_value_is_reported():

    result = run(make_ocr(front=nic_front(dob="Date of Birth: 31/02/1990")))

    assert result.fields["date_of_birth"].value is None
    assert "date_of_birth_invalid" in result.issues
    assert "date_of_birth_missing" not in result.issues


def test_missing_required_field_is_reported():

    result = run(make_ocr(front=("NIC No: 1990 1370 0000",)))

    assert "full_name_missing" in result.issues


def test_model_fills_leftover_from_unused_lines():

    ocr = make_ocr(front=("TEST CITIZEN SAMPLE", "NIC No: 1990 1370 0000", "Date of Birth: 16/05/1990"))
    provider = make_provider([json.dumps({"full_name": "TEST CITIZEN SAMPLE", "gender": None, "place_of_birth": None, "address": None, "date_of_issue": None})])

    result = run(ocr, provider, images=[make_image("front")])

    name = result.fields["full_name"]
    assert name.value == "Test Citizen Sample"
    assert name.origin == "model"
    assert name.confidence == "medium"
    assert name.side is None
    assert "1990 1370 0000" not in provider.chat_model.received[0][1].content


def test_model_value_failing_normalization_is_invalid():

    ocr = make_ocr(front=nic_front() + ("SOMEDAY",))
    provider = make_provider([json.dumps({"date_of_issue": "SOMEDAY"})])

    result = run(ocr, provider, images=[make_image("front")])

    assert "date_of_issue_invalid" in result.issues


def test_alignment_skipped_when_time_is_short():

    provider = make_provider()

    result = run(make_ocr(front=nic_front()), provider, left=lambda: 2)

    assert "alignment_skipped" in result.issues
    assert provider.chat_model.received == []


def test_alignment_unavailable():

    ocr = make_ocr(front=nic_front() + ("LEFTOVER LINE",))

    result = run(ocr, make_provider(fail=True))

    assert "alignment_unavailable" in result.issues
    assert result.fields["nic_number"].value == NEW_NIC


def test_alignment_invalid():

    ocr = make_ocr(front=nic_front() + ("LEFTOVER LINE",))

    result = run(ocr, make_provider([json.dumps({"salary": "x"})]))

    assert "alignment_invalid" in result.issues


def test_unreadable_image():

    provider = make_provider()

    result = run(make_ocr(), provider)

    assert "unreadable_image" in result.issues
    for name in ("nic_number", "full_name", "date_of_birth"):
        assert f"{name}_missing" in result.issues
    assert provider.chat_model.received == []


def test_birth_certificate_fields():

    ocr = make_ocr(front=(
        "Name of Child: SAMPLE CHILD",
        "Date of Birth: 01 January 2015",
        "Sex: Female",
        "Father's Name: SAMPLE FATHER",
        "Mother's Name: SAMPLE MOTHER",
        "Serial No: 1234",
    ))

    result = run(ocr, images=[make_image("front")], document_type="birth_certificate")

    assert result.fields["full_name"].value == "Sample Child"
    assert result.fields["date_of_birth"].value == "2015-01-01"
    assert result.fields["gender"].value == "female"
    assert result.fields["father_full_name"].value == "Sample Father"
    assert result.fields["mother_full_name"].value == "Sample Mother"
    assert result.fields["certificate_number"].value == "1234"
    assert result.nic_format is None


@pytest.mark.parametrize("document_type, images", [
    ("nic", []),
    ("nic", [make_image("front"), make_image("back"), make_image("front")]),
    ("nic", [make_image("front"), make_image("front")]),
    ("nic", [make_image("back")]),
    ("birth_certificate", [make_image("front"), make_image("back")]),
    ("passport", [make_image("front")]),
])
def test_image_rules(document_type, images):

    agent = ExtractionAgent(FakeOcrEngine(result=make_nic_ocr()), today=today)

    with pytest.raises(ExtractionInputError):
        agent.extract(document_type, images, seconds_left)


@pytest.mark.parametrize("error_class", [OcrUnavailableError, OcrRejectedError])
def test_ocr_errors_propagate(error_class):

    error = error_class("x")
    agent = ExtractionAgent(FakeOcrEngine(error=error), today=today)

    with pytest.raises(error_class) as raised:
        agent.extract("nic", IMAGES, seconds_left)

    assert raised.value is error


def test_logs_hold_no_values(caplog):

    with caplog.at_level(logging.INFO):
        run(make_nic_ocr())

    records = [record for record in caplog.records if record.getMessage() == "document extracted"]
    assert len(records) == 1

    for record in caplog.records:
        text = " ".join([record.getMessage(), str(record.__dict__)])
        for secret in ("TEST CITIZEN", "Test Citizen", NEW_NIC, "Temple"):
            assert secret not in text


def test_gender_checked_without_birth_date():

    result = run(make_ocr(front=("Name: TEST CITIZEN SAMPLE", "Sex: F", "NIC No: 1990 1370 0000")))

    assert "nic_gender_mismatch" in result.issues
    assert result.fields["gender"].confidence == "low"
    assert "date_of_birth_missing" in result.issues


def test_impossible_nic_is_invalid():

    result = run(make_ocr(front=("NIC No: 199036700000",)))

    assert result.fields["nic_number"].value is None
    assert "nic_number_invalid" in result.issues
    assert result.nic_format is None
