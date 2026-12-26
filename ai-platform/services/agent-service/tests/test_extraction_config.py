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


# Vision engine

VISION = {"EXTRACTION_ENABLED": "true", "EXTRACTION_OCR_ENGINE": "vision", "LLM_MODEL": "chat-deployment-test"}


def test_vision_defaults():

    settings = load(**VISION)

    assert settings.ocr_engine == "vision"
    assert settings.vision_model == "chat-deployment-test"
    assert settings.vision_max_tokens == 2000
    assert settings.ocr_fallback == "tesseract"


def test_vision_values_override_defaults():

    values = {
        "EXTRACTION_VISION_MODEL": "vision-deployment-test",
        "EXTRACTION_VISION_MAX_TOKENS": "4096",
        "EXTRACTION_OCR_FALLBACK": "none",
    }

    settings = load(**VISION, **values)

    assert settings.vision_model == "vision-deployment-test"
    assert settings.vision_max_tokens == 4096
    assert settings.ocr_fallback == "none"


@pytest.mark.parametrize("model", ["qwen.qwen3-vl-235b-a22b-instruct", "openai.gpt-oss-120b-1:0"])
def test_bedrock_model_ids_accepted(model):

    settings = load(**VISION, EXTRACTION_VISION_MODEL=model)

    assert settings.vision_model == model


@pytest.mark.parametrize(
    "values",
    [
        {"LLM_MODEL": " ", "EXTRACTION_VISION_MODEL": ""},
        {"EXTRACTION_VISION_MODEL": "https://x"},
        {"EXTRACTION_VISION_MAX_TOKENS": "100"},
        {"EXTRACTION_VISION_MAX_TOKENS": "4097"},
        {"EXTRACTION_OCR_FALLBACK": "cloud"},
    ],
)
def test_invalid_vision_values_rejected(values):

    with pytest.raises(ExtractionConfigError):
        load(**{**VISION, **values})


def test_vision_values_ignored_for_local_engines():

    settings = load(EXTRACTION_ENABLED="true", LLM_MODEL="chat-deployment-test", EXTRACTION_OCR_FALLBACK="paddle")

    assert settings.vision_model is None
    assert settings.ocr_fallback == "none"
