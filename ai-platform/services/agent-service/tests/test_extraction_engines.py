"""Tests for build_ocr_engines in app/api/extraction.py: which OCR engines the settings give."""

import pytest
from helpers import make_settings

from app.agents.extraction_agent.config import (
    ExtractionConfigError,
    load_extraction_settings,
)
from app.api import extraction
from app.llm.provider import create_llm_provider
from app.tools.local_ocr import LocalOcrEngine
from app.tools.vision_ocr import FallbackOcrEngine, VisionOcrEngine


def extraction_settings(**values):

    environ = {"EXTRACTION_ENABLED": "true", "LLM_MODEL": "vision-deployment-test", **values}

    return load_extraction_settings(environ=environ)


def stub_check(monkeypatch, error=None):

    # Replace the startup tool check and record which engines it was asked about
    checked = []

    def check(engine):

        checked.append(engine)
        if error is not None:
            raise error

    monkeypatch.setattr(extraction, "check_local_ocr", check)

    return checked


def build(settings):

    provider = create_llm_provider(make_settings())

    return extraction.build_ocr_engines(settings, provider)


def test_vision_without_fallback(monkeypatch):

    pytest.importorskip("PIL.Image")
    checked = stub_check(monkeypatch)

    engine, second = build(extraction_settings(EXTRACTION_OCR_ENGINE="vision", EXTRACTION_OCR_FALLBACK="none"))

    assert isinstance(engine, VisionOcrEngine)
    assert engine.provider.settings.model == "vision-deployment-test"
    assert engine.provider.settings.max_tokens == 2000
    assert second is None
    assert checked == []


def test_vision_with_tesseract_fallback(monkeypatch):

    pytest.importorskip("PIL.Image")
    checked = stub_check(monkeypatch)

    engine, second = build(extraction_settings(EXTRACTION_OCR_ENGINE="vision"))

    assert isinstance(engine, FallbackOcrEngine)
    assert isinstance(engine.primary, VisionOcrEngine)
    assert isinstance(engine.fallback, LocalOcrEngine)
    assert second is None
    assert checked == ["tesseract"]


def test_missing_fallback_tools_leave_vision_alone(monkeypatch):

    pytest.importorskip("PIL.Image")
    stub_check(monkeypatch, error=ExtractionConfigError("synthetic: not installed"))

    engine, second = build(extraction_settings(EXTRACTION_OCR_ENGINE="vision"))

    assert isinstance(engine, VisionOcrEngine)
    assert second is None


def test_tesseract_keeps_the_sparse_second_reading(monkeypatch):

    checked = stub_check(monkeypatch)

    engine, second = extraction.build_ocr_engines(extraction_settings(EXTRACTION_OCR_ENGINE="tesseract"), None)

    assert isinstance(engine, LocalOcrEngine)
    assert isinstance(second, LocalOcrEngine)
    assert second.layout == "sparse"
    assert checked == ["tesseract"]


def test_missing_local_engine_tools_fail_startup(monkeypatch):

    stub_check(monkeypatch, error=ExtractionConfigError("synthetic: not installed"))

    with pytest.raises(ExtractionConfigError):
        extraction.build_ocr_engines(extraction_settings(), None)
