"""Actual local Poppler/Tesseract checks; no network or AI provider is used."""

import io
import os
import shutil

import pytest
from extraction_fixtures import (
    BACK,
    BIRTH_CERTIFICATE,
    EXPECTED,
    FRONT,
    combined_pdf,
    image_bytes,
    scanned_pdf,
    tamil_image_bytes,
    text_pdf,
)
from fastapi.testclient import TestClient
from pypdf import PdfReader, PdfWriter

from app.extraction.models import ExtractionError
from app.extraction.pipeline import extract_document
from app.extraction.review import app


@pytest.fixture(scope="module")
def native_tools():
    missing = [
        name
        for name in ("tesseract", "pdfinfo", "pdftotext", "pdftoppm")
        if shutil.which(name) is None
    ]
    if missing:
        if os.environ.get("GOVAI_EXTRACTION_REQUIRED") == "1":
            pytest.fail("The mandatory extraction image is missing its native tools")
        pytest.skip("Run the extraction-check Docker target for actual OCR acceptance")


def values(result):
    return {key: field.value for key, field in result.fields.items()}


def test_actual_native_pdf_produces_candidates_without_ocr(native_tools):
    result = extract_document(text_pdf([FRONT + BACK]), "application/pdf")
    assert [page.method for page in result.pages] == ["native"]
    assert values(result) == EXPECTED
    assert result.review_required


def test_actual_scanned_pdf_is_rendered_before_tesseract(native_tools):
    result = extract_document(scanned_pdf(image_bytes(FRONT + BACK)), "application/pdf")
    assert [page.method for page in result.pages] == ["ocr"]
    assert values(result) == EXPECTED
    assert result.pages[0].lines[0].bbox is not None
    assert "ocr_confidence_uncalibrated" in result.flags


def test_actual_mixed_document_keeps_both_pages_and_does_not_duplicate_fields(
    native_tools,
):
    data = combined_pdf(text_pdf([FRONT]), scanned_pdf(image_bytes(BACK)))
    result = extract_document(data, "application/pdf")
    assert [(page.page, page.method) for page in result.pages] == [
        (1, "native"),
        (2, "ocr"),
    ]
    assert values(result) == EXPECTED
    assert result.fields["address"].source_pages == (2, 2)


def test_actual_multi_page_pdf_preserves_page_order(native_tools):
    result = extract_document(text_pdf([FRONT, BACK]), "application/pdf")
    assert [(page.page, page.method) for page in result.pages] == [
        (1, "native"),
        (2, "native"),
    ]
    assert values(result) == EXPECTED


def test_actual_image_input_reaches_tesseract_without_pdf_conversion(native_tools):
    result = extract_document(image_bytes(FRONT + BACK), "image/png")
    assert values(result) == EXPECTED
    assert result.pages[0].method == "ocr"


def test_actual_bad_pdf_is_rejected_without_leaking_its_content(native_tools, caplog):
    with pytest.raises(ExtractionError) as error:
        extract_document(b"%PDF-1.4\nprivate-199512345678", "application/pdf")
    assert "199512345678" not in str(error.value) + caplog.text


def test_actual_blank_scan_remains_unconfirmed_and_reports_missing_fields(native_tools):
    result = extract_document(scanned_pdf(image_bytes()), "application/pdf")
    assert "blank_page" in result.flags
    assert all(field.value is None for field in result.fields.values())
    assert result.review_required


def test_reprocessing_same_input_does_not_confirm_or_change_profile_data(native_tools):
    data = text_pdf([FRONT + BACK])
    first = extract_document(data, "application/pdf")
    second = extract_document(data, "application/pdf")
    assert values(first) == values(second) == EXPECTED
    assert first.review_required and second.review_required
    assert all(not field.confirmed for field in second.fields.values())


def test_actual_encrypted_pdf_returns_a_fixed_failure(native_tools, caplog):
    writer = PdfWriter()
    writer.append(PdfReader(io.BytesIO(text_pdf([FRONT]))))
    writer.encrypt("synthetic-test-only")
    data = io.BytesIO()
    writer.write(data)
    with pytest.raises(ExtractionError) as error:
        extract_document(data.getvalue(), "application/pdf")
    assert error.value.code in ("encrypted_pdf", "processing_failed")
    assert "synthetic-test-only" not in str(error.value) + caplog.text


def test_actual_pdf_over_page_limit_is_rejected(native_tools):
    with pytest.raises(ExtractionError, match="page_limit"):
        extract_document(text_pdf([FRONT] * 11), "application/pdf")


def test_actual_printed_tamil_png_upload_preserves_tamil_text(native_tools):
    with TestClient(app, base_url="http://localhost:8095") as client:
        response = client.post(
            "/extract",
            content=tamil_image_bytes(),
            headers={
                "Origin": "http://localhost:8095",
                "X-GovAI-Review": "1",
                "Content-Type": "image/png",
                "X-OCR-Language": "ta",
            },
        )
    assert response.status_code == 200
    result = response.json()
    assert "மாதிரி" in result["full_text"]
    assert "குழந்தை" in result["full_text"]
    assert "2002" in result["full_text"]
    assert result["language"] == "ta"
    assert result["review_required"] and not result["saved"]


@pytest.mark.parametrize("media_type", ["application/pdf", "image/png"])
def test_full_birth_certificate_upload_uses_actual_tools_and_keeps_extra_details(
    native_tools,
    media_type,
):
    data = (
        text_pdf([BIRTH_CERTIFICATE])
        if media_type == "application/pdf"
        else image_bytes(BIRTH_CERTIFICATE)
    )
    with TestClient(app, base_url="http://localhost:8095") as client:
        response = client.post(
            "/extract",
            content=data,
            headers={
                "Origin": "http://localhost:8095",
                "X-GovAI-Review": "1",
                "Content-Type": media_type,
            },
        )
    assert response.status_code == 200
    result = response.json()
    for value in (
        "TEST-BC-0001",
        "SYNTHETIC CHILD",
        "SYNTHETIC TOWN",
        "SYNTHETIC MOTHER",
        "SYNTHETIC FATHER",
        "SAMPLE DATA ONLY",
    ):
        assert value in result["full_text"]
    assert "missing_field" not in result["flags"]
    assert result["review_required"] and not result["saved"]
