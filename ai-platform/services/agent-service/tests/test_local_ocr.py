"""Tests for app/tools/local_ocr.py: the local OCR tools behind the extraction agent's OCR port.

The OCR tools are replaced by fake readers, so no Tesseract or Paddle is needed;
the Pillow tests are skipped when Pillow is not installed. All text is synthetic.
"""

import io
import math

import pytest
from extraction_fakes import (
    NEW_NIC,
    NIC_BACK_LINES,
    NIC_FRONT_LINES,
    TODAY,
    make_image,
)

from app.agents.extraction_agent.agent import ExtractionAgent
from app.agents.extraction_agent.config import ExtractionConfigError
from app.agents.extraction_agent.ports import OcrRejectedError, OcrUnavailableError
from app.agents.extraction_agent.schemas import MAX_OCR_LINES, MAX_OCR_TEXT_LENGTH
from app.extraction.models import ExtractionError, TextLine
from app.tools import local_ocr
from app.tools.local_ocr import LocalOcrEngine, check_local_ocr

# Fakes

class FakeReader:
    """A reader like LocalOCR that returns canned lines per page, or raises a canned error."""

    def __init__(self, pages, error=None):

        self.pages = pages
        self.error = error

    def recognize(self, image, page_number):

        if self.error is not None:
            raise self.error

        lines = []
        for number, (text, confidence) in enumerate(self.pages.get(page_number, ()), 1):
            lines.append(TextLine(text, page_number, number, confidence))

        return tuple(lines), ()


class ReaderFactory:
    """Records how each reader was made and hands out one FakeReader."""

    def __init__(self, reader):

        self.reader = reader
        self.calls = []

    def __call__(self, engine, layout, timeout_seconds):

        self.calls.append((engine, layout, timeout_seconds))

        return self.reader


def make_engine(pages=None, error=None, engine="tesseract"):

    factory = ReaderFactory(FakeReader(pages or {}, error))
    ocr_engine = LocalOcrEngine(engine, "block", make_reader=factory, shrink=lambda data: data)

    return ocr_engine, factory


def lines_of(texts, confidence=95.0):

    pairs = []
    for text in texts:
        pairs.append((text, confidence))

    return pairs


def no_limit():

    return 40.0


# Reading lines

def test_lines_keep_side_order_and_engine():

    engine, factory = make_engine({1: lines_of(["Name: TEST CITIZEN"]), 2: lines_of(["Address"])})

    result = engine.read([make_image("front"), make_image("back")], no_limit)

    assert result.engine == "local_tesseract"
    assert [(line.side, line.text) for line in result.lines] == [("front", "Name: TEST CITIZEN"), ("back", "Address")]
    assert result.lines[0].confidence == pytest.approx(0.95)
    assert factory.calls == [("tesseract", "block", 40.0), ("tesseract", "block", 40.0)]


def test_paddle_engine_name():

    engine, factory = make_engine({1: lines_of(["NATIONAL IDENTITY CARD"])}, engine="paddle")

    result = engine.read([make_image("front")], no_limit)

    assert result.engine == "local_paddle"
    assert factory.calls[0][0] == "paddle"


@pytest.mark.parametrize(("score", "expected"), [(None, None), (150.0, 1.0), (-3.0, 0.0), (math.nan, None), (60.0, 0.6)])
def test_confidence_scaled_and_clamped(score, expected):

    engine, _ = make_engine({1: [("Sex: M", score)]})

    result = engine.read([make_image("front")], no_limit)

    if expected is None:
        assert result.lines[0].confidence is None
    else:
        assert result.lines[0].confidence == pytest.approx(expected)


def test_long_lines_cut_and_blank_lines_dropped():

    engine, _ = make_engine({1: lines_of(["   ", "A" * (MAX_OCR_TEXT_LENGTH + 50), "Sex:   M"])})

    result = engine.read([make_image("front")], no_limit)

    assert [len(line.text) for line in result.lines] == [MAX_OCR_TEXT_LENGTH, 6]
    assert result.lines[1].text == "Sex: M"


def test_line_limit_kept():

    engine, _ = make_engine({1: lines_of([f"LINE {number}" for number in range(MAX_OCR_LINES + 40)])})

    result = engine.read([make_image("front")], no_limit)

    assert len(result.lines) == MAX_OCR_LINES


# Time and errors

def test_reader_gets_the_time_left():

    engine, factory = make_engine({1: lines_of(["Sex: M"])})

    engine.read([make_image("front")], lambda: 12.5)

    assert factory.calls[0][2] == 12.5


def test_no_time_left_is_unavailable():

    engine, factory = make_engine({1: lines_of(["Sex: M"])})

    with pytest.raises(OcrUnavailableError):
        engine.read([make_image("front")], lambda: 1.0)

    assert factory.calls == []


@pytest.mark.parametrize("code", ["processing_timeout", "tool_unavailable", "engine_unavailable"])
def test_tool_down_is_unavailable(code):

    engine, _ = make_engine(error=ExtractionError(code))

    with pytest.raises(OcrUnavailableError) as error:
        engine.read([make_image("front")], no_limit)

    assert str(error.value) == "OCR engine unavailable"


@pytest.mark.parametrize("code", ["invalid_document", "pixel_limit", "unsupported_type", "processing_failed", "output_limit"])
def test_unreadable_image_is_rejected(code):

    engine, _ = make_engine(error=ExtractionError(code))

    with pytest.raises(OcrRejectedError) as error:
        engine.read([make_image("front")], no_limit)

    assert str(error.value) == "OCR engine could not read the image"


# The agent with the local engine

def test_agent_reads_a_nic_through_the_local_engine():

    engine, _ = make_engine({1: lines_of(NIC_FRONT_LINES), 2: lines_of(NIC_BACK_LINES)})
    agent = ExtractionAgent(engine, None, today=lambda: TODAY)

    result = agent.extract("nic", [make_image("front"), make_image("back")], no_limit)

    assert result.fields["nic_number"].value == NEW_NIC
    assert result.fields["date_of_birth"].value == "1990-05-16"
    assert result.nic_format == "new"


def test_unreadable_document_is_an_issue_not_an_error():

    engine, _ = make_engine({1: []})
    agent = ExtractionAgent(engine, None, today=lambda: TODAY)

    result = agent.extract("nic", [make_image("front")], no_limit)

    assert "unreadable_image" in result.issues
    assert result.fields["nic_number"].value is None


# Startup checks

def test_missing_tesseract_fails_startup(monkeypatch):

    monkeypatch.setattr(local_ocr.importlib.util, "find_spec", lambda name: object())
    monkeypatch.setattr(local_ocr.shutil, "which", lambda name: None)

    with pytest.raises(ExtractionConfigError, match="tesseract"):
        check_local_ocr("tesseract")


def test_missing_pillow_fails_startup(monkeypatch):

    monkeypatch.setattr(local_ocr.importlib.util, "find_spec", lambda name: None)

    with pytest.raises(ExtractionConfigError, match="Pillow"):
        check_local_ocr("tesseract")


def test_missing_paddle_fails_startup(monkeypatch):

    monkeypatch.setattr(local_ocr.importlib.util, "find_spec", lambda name: None if name == "paddleocr" else object())

    with pytest.raises(ExtractionConfigError, match="paddleocr"):
        check_local_ocr("paddle")


def test_tools_present_pass(monkeypatch):

    monkeypatch.setattr(local_ocr.importlib.util, "find_spec", lambda name: object())
    monkeypatch.setattr(local_ocr.shutil, "which", lambda name: "/usr/bin/tesseract")

    check_local_ocr("tesseract")
    check_local_ocr("paddle")


# Shrinking large images (needs Pillow)

def jpeg_of(width, height):

    image_module = pytest.importorskip("PIL.Image")
    output = io.BytesIO()
    image_module.new("RGB", (width, height), "white").save(output, format="JPEG")
    data = output.getvalue()

    return data


def test_small_image_unchanged():

    data = jpeg_of(800, 500)

    assert local_ocr.fit_pixels(data) is data


def test_large_image_shrunk_under_the_limit():

    image_module = pytest.importorskip("PIL.Image")
    from app.extraction.ocr import MAX_PIXELS

    shrunk = local_ocr.fit_pixels(jpeg_of(4640, 3480))

    with image_module.open(io.BytesIO(shrunk)) as image:
        assert image.format == "JPEG"
        assert image.width * image.height <= MAX_PIXELS


def test_huge_image_refused(monkeypatch):

    data = jpeg_of(4000, 3200)
    monkeypatch.setattr(local_ocr, "MAX_SOURCE_PIXELS", 12_500_000)

    with pytest.raises(ExtractionError, match="pixel_limit"):
        local_ocr.fit_pixels(data)


def test_garbage_is_invalid():

    pytest.importorskip("PIL.Image")

    with pytest.raises(ExtractionError, match="invalid_document"):
        local_ocr.fit_pixels(b"\xff\xd8\xffnot really a jpeg")
