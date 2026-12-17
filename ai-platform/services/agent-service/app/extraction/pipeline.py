"""Classify private English PDFs/images and return unconfirmed candidate fields."""

import re
import time

from app.extraction.fields import parse_fields
from app.extraction.models import (
    ExtractionError,
    ExtractionResult,
    PageResult,
    TextLine,
)
from app.extraction.ocr import OCR_LANGUAGES, OCR_LAYOUTS, LocalOCR
from app.extraction.paddle import PaddleLocalOCR

# Provisional resource limits for the offline proof of concept, not agreed product
# acceptance thresholds. No page, text, filename or field value is logged here.

MAX_DOCUMENT_BYTES = 10 * 1024 * 1024
MAX_PAGES = 10
MAX_PAGE_CHARACTERS = 100_000
MIN_NATIVE_CHARACTERS = 20
OTHER_SCRIPTS = re.compile(r"[\u0b80-\u0bff\u0d80-\u0dff]")


def native_lines(text, page_number):
    return tuple(
        TextLine(line.strip(), page_number, number)
        for number, line in enumerate(text.splitlines(), 1)
        if line.strip()
    )


def extract_document(
    data,
    media_type,
    *,
    language="en",
    engine=None,
    include_fields=True,
    layout="block",
    ocr_engine="tesseract",
):
    """Offline worker primitive only; no public upload or profile-write API is exposed.

    An authenticated core-service job must supply owner-scoped input when this is
    integrated. This function has no model, RAG, storage or network dependency.
    """

    started = time.perf_counter()
    if language not in OCR_LANGUAGES or (include_fields and language != "en"):
        raise ExtractionError("unsupported_language")
    if layout not in OCR_LAYOUTS:
        raise ExtractionError("unsupported_layout")
    if ocr_engine not in ("tesseract", "paddle"):
        raise ExtractionError("unsupported_engine")
    if not isinstance(data, bytes) or not data:
        raise ExtractionError("invalid_document")
    if len(data) > MAX_DOCUMENT_BYTES:
        raise ExtractionError("size_limit")
    if engine is None:
        engine = (
            PaddleLocalOCR(language, layout)
            if ocr_engine == "paddle"
            else LocalOCR(language, layout)
        )
    try:
        pages = extract_pages(data, media_type, engine, language)
    except (OSError, ValueError):
        raise ExtractionError("processing_failed") from None

    # Manual document review keeps every recognized line, without assuming which
    # form or table fields the citizen will eventually need.

    fields = parse_fields(pages) if include_fields else {}
    flags = {flag for page in pages for flag in page.flags}
    flags.update(flag for candidate in fields.values() for flag in candidate.flags)
    return ExtractionResult(
        tuple(pages),
        fields,
        tuple(sorted(flags)),
        time.perf_counter() - started,
    )


def extract_pages(data, media_type, engine, language="en"):
    """Keep page routing separate from the candidate result and error boundary."""

    pages = []
    if media_type == "application/pdf":
        if not data.startswith(b"%PDF-"):
            raise ExtractionError("invalid_document")

        # Native parsing is bounded by the same child-process timeout as OCR.
        # Child stderr is discarded; document diagnostics never enter app logs.

        texts = engine.read_pdf(data, MAX_PAGES, MAX_PAGE_CHARACTERS)
        for number, text in enumerate(texts, 1):
            if len(text.strip()) >= MIN_NATIVE_CHARACTERS and "\ufffd" not in text:
                unexpected_script = re.search(r"[\u0d80-\u0dff]", text) or (
                    language == "en" and OTHER_SCRIPTS.search(text)
                )
                flags = ("unsupported_language",) if unexpected_script else ()
                pages.append(
                    PageResult(number, "native", native_lines(text, number), flags)
                )
            else:
                image = engine.render_pdf_page(data, number)
                lines, flags = engine.recognize(image, number)
                pages.append(
                    PageResult(number, getattr(engine, "method", "ocr"), lines, flags)
                )
    elif media_type in ("image/png", "image/jpeg"):
        signature_ok = (
            media_type == "image/png"
            and data.startswith(b"\x89PNG\r\n\x1a\n")
            or media_type == "image/jpeg"
            and data.startswith(b"\xff\xd8\xff")
        )
        if not signature_ok:
            raise ExtractionError("invalid_document")
        lines, flags = engine.recognize(data, 1)
        pages.append(PageResult(1, getattr(engine, "method", "ocr"), lines, flags))
    else:
        raise ExtractionError("unsupported_type")

    return pages
