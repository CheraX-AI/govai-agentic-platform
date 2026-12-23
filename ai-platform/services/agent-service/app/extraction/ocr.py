"""Bounded local Poppler/Tesseract calls; never forward child-process diagnostics."""

import csv
import io
import math
import re
import shutil
import struct
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory, TemporaryFile

from PIL import Image, ImageOps, UnidentifiedImageError

from app.extraction.models import ExtractionError, TextLine

MAX_PIXELS = 12_000_000
MAX_OUTPUT_BYTES = 8 * 1024 * 1024
TOOL_TIMEOUT_SECONDS = 20

# Browser options map only to these fixed Tesseract values. No arbitrary flags,
# trained-data paths or command fragments can come from an upload request.

OCR_LANGUAGES = {"en": "eng", "ta": "tam", "ta-en": "tam+eng"}
OCR_LAYOUTS = {"block": "6", "document": "3", "sparse": "11"}


def run_tool(arguments, *, timeout_seconds=TOOL_TIMEOUT_SECONDS):
    executable = shutil.which(arguments[0])
    if executable is None:
        raise ExtractionError("tool_unavailable")
    try:
        # A private temporary file avoids buffering arbitrary child stdout in RAM.
        # The worker container also needs a bounded temporary filesystem.

        with TemporaryFile() as output:
            result = subprocess.run(
                [executable, *arguments[1:]],
                stdin=subprocess.DEVNULL,
                stdout=output,
                stderr=subprocess.DEVNULL,
                timeout=timeout_seconds,
                check=False,
            )
            output.seek(0)
            data = output.read(MAX_OUTPUT_BYTES + 1)
    except subprocess.TimeoutExpired:
        raise ExtractionError("processing_timeout") from None
    except OSError:
        raise ExtractionError("processing_failed") from None
    if result.returncode != 0:
        raise ExtractionError("processing_failed")
    if len(data) > MAX_OUTPUT_BYTES:
        raise ExtractionError("output_limit")
    return data


def load_image(data):
    """Validate bounded image input and return an independent, oriented RGB copy."""

    try:
        with Image.open(io.BytesIO(data)) as source:
            if (
                source.format not in ("PNG", "JPEG")
                or getattr(source, "n_frames", 1) != 1
            ):
                raise ExtractionError("unsupported_type")
            if source.width * source.height > MAX_PIXELS:
                raise ExtractionError("pixel_limit")
            source.verify()
        with Image.open(io.BytesIO(data)) as source:
            image = ImageOps.exif_transpose(source)
            if image.mode in ("RGBA", "LA") or "transparency" in image.info:
                layer = image.convert("RGBA")
                background = Image.new("RGBA", layer.size, "white")
                background.alpha_composite(layer)
                image = background.convert("RGB")
            return image.convert("RGB")
    except ExtractionError:
        raise
    except (UnidentifiedImageError, OSError, ValueError, SyntaxError, struct.error, Image.DecompressionBombError):
        raise ExtractionError("invalid_document") from None


def preprocess_image(data):
    """Normalize contrast after validation, without changing the original upload."""

    grey = ImageOps.grayscale(load_image(data))
    blank = grey.getextrema()[0] == grey.getextrema()[1]
    grey = ImageOps.autocontrast(grey)
    if not blank and max(grey.size) < 1600:
        scale = min(2, 1600 / max(grey.size))
        size = (round(grey.width * scale), round(grey.height * scale))
        if size[0] * size[1] <= MAX_PIXELS:
            grey = grey.resize(size, Image.Resampling.LANCZOS)
    target = io.BytesIO()
    grey.save(target, format="PNG")
    return target.getvalue(), blank


def parse_tsv(data, page_number):
    """Preserve source boxes and OCR confidence; confidence is not field accuracy."""

    if len(data) > MAX_OUTPUT_BYTES:
        raise ExtractionError("output_limit")
    groups = {}
    try:
        # Tesseract emits literal quote characters in its text column, not CSV
        # quoting. Treating a quote as a field opener consumes later TSV rows.

        rows = csv.DictReader(
            io.StringIO(data.decode("utf-8")), delimiter="\t", quoting=csv.QUOTE_NONE
        )
        required = {
            "level",
            "block_num",
            "par_num",
            "line_num",
            "text",
            "conf",
            "left",
            "top",
            "width",
            "height",
        }
        if not required <= set(rows.fieldnames or ()):
            raise ValueError()
        for row in rows:
            if None in row or any(value is None for value in row.values()):
                raise ValueError()
            if row["level"] != "5" or not row["text"].strip():
                continue
            confidence = float(row["conf"])
            if not math.isfinite(confidence) or not 0 <= confidence <= 100:
                raise ValueError()
            key = tuple(int(row[name]) for name in ("block_num", "par_num", "line_num"))
            box = tuple(int(row[name]) for name in ("left", "top", "width", "height"))
            if any(value < 0 for value in box) or len(groups) > 5000:
                raise ValueError()
            groups.setdefault(key, []).append((row["text"], confidence, box))
        lines = []
        for number, words in enumerate(groups.values(), 1):
            left = min(box[0] for _, _, box in words)
            top = min(box[1] for _, _, box in words)
            right = max(box[0] + box[2] for _, _, box in words)
            bottom = max(box[1] + box[3] for _, _, box in words)
            lines.append(
                TextLine(
                    " ".join(text for text, _, _ in words),
                    page_number,
                    number,
                    sum(confidence for _, confidence, _ in words) / len(words),
                    (left, top, right - left, bottom - top),
                )
            )
        return tuple(lines)
    except (ValueError, TypeError, KeyError, UnicodeError, csv.Error):
        raise ExtractionError("processing_failed") from None


class LocalOCR:
    def __init__(self, language="en", layout="block", timeout_seconds=None):
        if language not in OCR_LANGUAGES:
            raise ExtractionError("unsupported_language")
        if layout not in OCR_LAYOUTS:
            raise ExtractionError("unsupported_layout")
        self.language = OCR_LANGUAGES[language]
        self.layout = OCR_LAYOUTS[layout]
        # A caller with a deadline may shorten the recognition timeout, never lengthen it
        self.timeout_seconds = min(
            TOOL_TIMEOUT_SECONDS, timeout_seconds or TOOL_TIMEOUT_SECONDS
        )

    def read_pdf(self, data, max_pages, max_characters):
        with TemporaryDirectory(prefix="govai-extraction-") as directory:
            source = Path(directory) / "source.pdf"
            source.write_bytes(data)
            info = run_tool(["pdfinfo", str(source)]).decode("utf-8", errors="replace")
            if re.search(r"^Encrypted:\s+yes", info, re.MULTILINE):
                raise ExtractionError("encrypted_pdf")
            match = re.search(r"^Pages:\s+([0-9]+)\s*$", info, re.MULTILINE)
            if match is None or int(match[1]) < 1:
                raise ExtractionError("invalid_document")
            count = int(match[1])
            if count > max_pages:
                raise ExtractionError("page_limit")
            pages = []
            for number in range(1, count + 1):
                extracted = run_tool(
                    [
                        "pdftotext",
                        "-f",
                        str(number),
                        "-l",
                        str(number),
                        "-enc",
                        "UTF-8",
                        "-nopgbrk",
                        str(source),
                        "-",
                    ]
                )
                try:
                    text = extracted.decode("utf-8")
                except UnicodeError:
                    raise ExtractionError("processing_failed") from None
                if len(text) > max_characters:
                    raise ExtractionError("output_limit")
                pages.append(text)
            return pages

    def render_pdf_page(self, data, page_number):
        with TemporaryDirectory(prefix="govai-extraction-") as directory:
            root = Path(directory)
            source = root / "source.pdf"
            source.write_bytes(data)
            output = root / "page"

            # A bounded page and render size prevent unbounded full-document images.
            # Temporary names contain no citizen ID or original upload filename.

            run_tool(
                [
                    "pdftoppm",
                    "-f",
                    str(page_number),
                    "-l",
                    str(page_number),
                    "-singlefile",
                    "-r",
                    "300",
                    "-scale-to",
                    "3500",
                    "-png",
                    str(source),
                    str(output),
                ]
            )
            image = output.with_suffix(".png")
            if not image.is_file() or image.stat().st_size > MAX_OUTPUT_BYTES:
                raise ExtractionError("output_limit")
            return image.read_bytes()

    def recognize(self, image, page_number):
        normalized, blank = preprocess_image(image)
        if blank:
            return (), ("blank_page",)
        with TemporaryDirectory(prefix="govai-extraction-") as directory:
            path = Path(directory) / "page.png"
            path.write_bytes(normalized)
            data = run_tool(
                [
                    "tesseract",
                    str(path),
                    "stdout",
                    "-l",
                    self.language,
                    "--oem",
                    "1",
                    "--psm",
                    self.layout,
                    "--dpi",
                    "300",
                    "tsv",
                ],
                timeout_seconds=self.timeout_seconds,
            )
            lines = parse_tsv(data, page_number)
        flags = ("ocr_confidence_uncalibrated",) if lines else ("unreadable_page",)
        return lines, flags
