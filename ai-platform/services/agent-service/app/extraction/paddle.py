"""Optional bounded PaddleOCR adapter, sharing PDF handling with local Tesseract."""

import json
import math
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from app.extraction.models import ExtractionError, TextLine
from app.extraction.ocr import LocalOCR, preprocess_image, run_tool

PADDLE_TIMEOUT_SECONDS = 90
MODEL_ROOT = Path("/opt/govai-paddle-models")
DETECTION_MODEL = "PP-OCRv5_mobile_det"
RECOGNITION_MODELS = {
    "en": "en_PP-OCRv5_mobile_rec",
    "ta": "ta_PP-OCRv5_mobile_rec",
    "ta-en": "ta_PP-OCRv5_mobile_rec",
}


def parse_paddle_result(data, page_number):
    """Keep text/boxes separate; scores remain uncalibrated diagnostic values."""

    try:
        result = json.loads(data)
        if "error" in result:
            raise ExtractionError(result["error"])
        rows = result["lines"]
        if not isinstance(rows, list) or len(rows) > 5000:
            raise ValueError()
        lines = []
        characters = 0
        for number, row in enumerate(rows, 1):
            text = row["text"]
            score = float(row["score"])
            box = row["bbox"]
            if (
                not isinstance(text, str)
                or "\n" in text
                or "\t" in text
                or "\r" in text
                or not math.isfinite(score)
                or not 0 <= score <= 1
                or not isinstance(box, list)
                or len(box) != 4
                or any(
                    type(value) is not int or not 0 <= value <= 100_000 for value in box
                )
            ):
                raise ValueError()
            characters += len(text)
            if characters > 100_000:
                raise ExtractionError("output_limit")
            if text.strip():
                lines.append(
                    TextLine(text, page_number, number, score * 100, tuple(box))
                )
        return tuple(lines)
    except (ValueError, TypeError, KeyError, UnicodeError):
        raise ExtractionError("processing_failed") from None


class PaddleLocalOCR(LocalOCR):
    method = "paddle"

    def __init__(self, language="en", layout="block", timeout_seconds=None):
        super().__init__(language, layout)
        self.request_language = language
        # A caller with a deadline may shorten the recognition timeout, never lengthen it
        self.timeout_seconds = min(
            PADDLE_TIMEOUT_SECONDS, timeout_seconds or PADDLE_TIMEOUT_SECONDS
        )

    def recognize(self, image, page_number):
        normalized, blank = preprocess_image(image)
        if blank:
            return (), ("blank_page",)

        # The heavy runtime stays in a short-lived child process. It receives a
        # normalized local file, fixed language choice and no original filename.

        with TemporaryDirectory(prefix="govai-paddle-") as directory:
            source = Path(directory) / "page.png"
            source.write_bytes(normalized)
            data = run_tool(
                [
                    sys.executable,
                    "-m",
                    "app.extraction.paddle_worker",
                    "--language",
                    self.request_language,
                    "--input",
                    str(source),
                ],
                timeout_seconds=self.timeout_seconds,
            )
            lines = parse_paddle_result(data, page_number)
        flags = ("ocr_confidence_uncalibrated",) if lines else ("unreadable_page",)
        return lines, flags
