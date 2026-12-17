"""Tests for app/agents/extraction_agent/config.py: the EXTRACTION_* settings."""

import pytest

from app.agents.extraction_agent.config import (
    ExtractionConfigError,
    load_extraction_settings,
)


def load(**values):

    # Settings from the given values only, never from the real .env
    settings = load_extraction_settings(environ=values)

    return settings


def test_off_by_default():

    assert load() is None
    assert load(EXTRACTION_ENABLED="false") is None
    assert load(EXTRACTION_ENABLED="  ") is None


def test_on_with_defaults():

    settings = load(EXTRACTION_ENABLED="true")

    assert settings.document_types == ("nic",)
    assert settings.ocr_engine == "tesseract"
    assert settings.ocr_layout == "block"
    assert settings.deadline_seconds == 45
    assert settings.max_concurrent == 2
    assert settings.model_alignment is False


def test_all_values_read():

    settings = load(
        EXTRACTION_ENABLED="TRUE",
        EXTRACTION_DOCUMENT_TYPES="nic, birth_certificate",
        EXTRACTION_OCR_ENGINE="Paddle",
        EXTRACTION_OCR_LAYOUT="sparse",
        EXTRACTION_DEADLINE_SECONDS="60",
        EXTRACTION_MAX_CONCURRENT="1",
        EXTRACTION_MODEL_ALIGNMENT="true",
    )

    assert settings.document_types == ("nic", "birth_certificate")
    assert settings.ocr_engine == "paddle"
    assert settings.ocr_layout == "sparse"
    assert settings.deadline_seconds == 60
    assert settings.max_concurrent == 1
    assert settings.model_alignment is True


@pytest.mark.parametrize(
    "values",
    [
        {"EXTRACTION_ENABLED": "maybe"},
        {"EXTRACTION_DOCUMENT_TYPES": "passport"},
        {"EXTRACTION_DOCUMENT_TYPES": "nic,nic"},
        {"EXTRACTION_DOCUMENT_TYPES": " , "},
        {"EXTRACTION_OCR_ENGINE": "cloud"},
        {"EXTRACTION_OCR_LAYOUT": "6;echo"},
        {"EXTRACTION_DEADLINE_SECONDS": "5"},
        {"EXTRACTION_DEADLINE_SECONDS": "nan"},
        {"EXTRACTION_DEADLINE_SECONDS": "soon"},
        {"EXTRACTION_MAX_CONCURRENT": "9"},
        {"EXTRACTION_MAX_CONCURRENT": "1.5"},
        {"EXTRACTION_MODEL_ALIGNMENT": "on"},
    ],
)
def test_invalid_values_rejected(values):

    environ = {"EXTRACTION_ENABLED": "true", **values}

    with pytest.raises(ExtractionConfigError):
        load(**environ)


def test_error_names_the_variable():

    with pytest.raises(ExtractionConfigError, match="EXTRACTION_MAX_CONCURRENT"):
        load(EXTRACTION_ENABLED="true", EXTRACTION_MAX_CONCURRENT="0")
