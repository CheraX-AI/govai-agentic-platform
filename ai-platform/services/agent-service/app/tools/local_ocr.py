"""OCR engine for the extraction agent that reads images with the local Tesseract or PaddleOCR tools."""

import importlib.util
import io
import math
import shutil
import struct

from pydantic import ValidationError

from app.agents.extraction_agent.config import ExtractionConfigError
from app.agents.extraction_agent.ports import OcrRejectedError, OcrUnavailableError
from app.agents.extraction_agent.schemas import (
    MAX_OCR_LINES,
    MAX_OCR_TEXT_LENGTH,
    OcrLine,
    OcrResult,
)
from app.extraction.models import ExtractionError

ENGINE_NAMES = {"tesseract": "local_tesseract", "paddle": "local_paddle"}
OCR_LANGUAGE = "en"
# Codes that mean the tool is down or slow, so core-service may retry
UNAVAILABLE_CODES = frozenset({"tool_unavailable", "engine_unavailable", "processing_timeout"})
# Less time than this left means the caller has given up
MIN_OCR_SECONDS = 2
# Bigger images are refused outright; smaller ones above the OCR limit are shrunk
MAX_SOURCE_PIXELS = 50_000_000
SHRINK_MARGIN = 0.98
SHRINK_QUALITY = 90


# Public classes

class LocalOcrEngine:
    """Implements OcrEngine with app/extraction; a new reader is made per image so no state is shared."""

    def __init__(self, engine="tesseract", layout="block", make_reader=None, shrink=None):

        # make_reader and shrink are replaced in tests, which need no OCR tools
        self.engine = engine
        self.layout = layout
        self.name = ENGINE_NAMES[engine]
        self.make_reader = make_reader if make_reader is not None else make_local_reader
        self.shrink = shrink if shrink is not None else fit_pixels

    def read(self, images, seconds_left):
        """OcrResult with each image's lines in reading order. Raises OcrUnavailableError or OcrRejectedError."""

        lines = []
        for page, image in enumerate(images, 1):

            # Stop when the caller's time is nearly gone
            remaining = seconds_left()
            if remaining < MIN_OCR_SECONDS:
                raise OcrUnavailableError("No time left for OCR")

            try:
                # Fit the image to the tool's pixel limit, then read it within the time left
                data = self.shrink(image.data)
                reader = self.make_reader(self.engine, self.layout, remaining)
                text_lines, _ = reader.recognize(data, page)

            except ExtractionError as error:
                raise to_ocr_error(error.code) from None

            # Keep the lines with this image's side, up to the line limit
            for text_line in text_lines:
                if len(lines) >= MAX_OCR_LINES:
                    break
                line = to_ocr_line(text_line, image.side)
                if line is not None:
                    lines.append(line)

        result = OcrResult(engine=self.name, lines=lines)

        return result


# Public functions

def check_local_ocr(engine):
    """Raise ExtractionConfigError when the tools engine needs are not installed."""

    # Pillow decodes and checks every image before OCR
    if importlib.util.find_spec("PIL") is None:
        raise ExtractionConfigError("Pillow is not installed; install requirements.txt")

    if engine == "paddle":
        if importlib.util.find_spec("paddleocr") is None:
            raise ExtractionConfigError("paddleocr is not installed; EXTRACTION_OCR_ENGINE=paddle needs the Paddle image")
        return

    if shutil.which("tesseract") is None:
        raise ExtractionConfigError("tesseract is not installed; EXTRACTION_OCR_ENGINE=tesseract needs it")


def make_local_reader(engine, layout, timeout_seconds):
    """A Tesseract or PaddleOCR reader that stops after timeout_seconds."""

    # Imported here: the OCR tools need Pillow, which only extraction uses
    if engine == "paddle":
        from app.extraction.paddle import PaddleLocalOCR

        reader = PaddleLocalOCR(OCR_LANGUAGE, layout, timeout_seconds=timeout_seconds)
        return reader

    from app.extraction.ocr import LocalOCR

    reader = LocalOCR(OCR_LANGUAGE, layout, timeout_seconds=timeout_seconds)

    return reader


def fit_pixels(data):
    """The image bytes unchanged, or a JPEG shrunk to the OCR tools' pixel limit."""

    # Imported here: Pillow is only needed when extraction is on
    from PIL import Image, ImageOps, UnidentifiedImageError

    from app.extraction.ocr import MAX_PIXELS

    try:
        with Image.open(io.BytesIO(data)) as source:

            # Small enough images are read as they are
            width, height = source.size
            pixels = width * height
            if pixels <= MAX_PIXELS:
                return data
            if pixels > MAX_SOURCE_PIXELS:
                raise ExtractionError("pixel_limit")

            # Decode at a reduced size where the format allows it, then fix the orientation
            scale = math.sqrt(MAX_PIXELS * SHRINK_MARGIN / pixels)
            source.draft("RGB", (max(1, int(width * scale)), max(1, int(height * scale))))
            image = ImageOps.exif_transpose(source).convert("RGB")

            # Shrink to just under the limit and keep it as JPEG
            image = shrink_to_limit(image, MAX_PIXELS * SHRINK_MARGIN, Image.Resampling.LANCZOS)
            output = io.BytesIO()
            image.save(output, format="JPEG", quality=SHRINK_QUALITY)
            shrunk = output.getvalue()

    except ExtractionError:
        raise

    except (UnidentifiedImageError, OSError, ValueError, SyntaxError, struct.error, Image.DecompressionBombError):
        raise ExtractionError("invalid_document") from None

    return shrunk


# Helper functions

def shrink_to_limit(image, max_pixels, resample):

    # Resize only when the decoded image is still above the limit
    width, height = image.size
    if width * height <= max_pixels:
        return image

    scale = math.sqrt(max_pixels / (width * height))
    resized = image.resize((max(1, int(width * scale)), max(1, int(height * scale))), resample)

    return resized


def to_ocr_line(text_line, side):

    # Collapse spaces and cut very long lines; an empty line is dropped
    text = " ".join(text_line.text.split())[:MAX_OCR_TEXT_LENGTH]
    if not text:
        return None

    # The tools score 0-100; the agent bands 0-1 scores into high, medium or low
    confidence = None
    if text_line.confidence is not None and math.isfinite(text_line.confidence):
        confidence = min(1.0, max(0.0, text_line.confidence / 100))

    try:
        line = OcrLine(text=text, side=side, confidence=confidence)

    except ValidationError:
        return None

    return line


def to_ocr_error(code):

    # A down or slow tool may be retried; any other failure means this image cannot be read
    if code in UNAVAILABLE_CODES:
        error = OcrUnavailableError("OCR engine unavailable")
        return error

    error = OcrRejectedError("OCR engine could not read the image")

    return error
