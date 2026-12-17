"""Local upload boundary and full-text review checks using synthetic documents."""

from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app.extraction import pipeline, review
from app.extraction.models import ExtractionError

BASE = "http://localhost:8095"
HEADERS = {
    "Origin": BASE,
    "X-GovAI-Review": "1",
    "Content-Type": "application/pdf",
}
TEXT = "Birth certificate\nChild: SYNTHETIC CHILD\nRegister: TEST-0001\n<script>alert(1)</script>"


@pytest.fixture
def client():
    with TestClient(review.app, base_url=BASE) as connection:
        yield connection


@pytest.fixture
def extractor(monkeypatch):
    calls = []

    def extract(
        data,
        media_type,
        *,
        include_fields,
        language="en",
        layout="block",
        ocr_engine="tesseract",
    ):
        calls.append((data, media_type, include_fields))
        return pipeline.extract_document(
            data,
            media_type,
            include_fields=include_fields,
            engine=SimpleNamespace(read_pdf=lambda *args: [TEXT]),
            language=language,
            layout=layout,
            ocr_engine=ocr_engine,
        )

    monkeypatch.setattr(review, "extract_document", extract)
    return calls


def test_full_text_review_keeps_unlabelled_values_without_nic_field_selection(
    client,
    extractor,
    caplog,
):
    response = client.post("/extract", content=b"%PDF-synthetic", headers=HEADERS)
    assert response.status_code == 200
    result = response.json()
    assert result["full_text"] == TEXT
    assert result["pages"][0]["text"] == TEXT
    assert result["review_required"] and not result["saved"]
    assert "missing_field" not in result["flags"]
    assert "fields" not in result
    assert extractor == [(b"%PDF-synthetic", "application/pdf", False)]
    assert "SYNTHETIC CHILD" not in caplog.text


@pytest.mark.parametrize(
    "path,content_type",
    [
        ("/", "text/html"),
        ("/review.js", "text/javascript"),
        ("/review.css", "text/css"),
    ],
)
def test_review_assets_use_no_store_and_restrict_external_content(
    client, path, content_type
):
    response = client.get(path)
    assert response.status_code == 200
    assert response.headers["content-type"].startswith(content_type)
    assert response.headers["cache-control"] == "no-store"
    assert "frame-ancestors 'none'" in response.headers["content-security-policy"]
    assert "'unsafe-inline'" not in response.headers["content-security-policy"]


@pytest.mark.parametrize(
    "headers",
    [
        dict(HEADERS, Origin="https://untrusted.example"),
        {key: value for key, value in HEADERS.items() if key != "Origin"},
        {key: value for key, value in HEADERS.items() if key != "X-GovAI-Review"},
    ],
    ids=["foreign-origin", "no-origin", "no-custom-header"],
)
def test_cross_site_uploads_never_reach_extraction(client, extractor, headers):
    assert (
        client.post("/extract", content=b"%PDF-test", headers=headers).status_code
        == 403
    )
    assert not extractor


def test_untrusted_host_is_rejected(client, extractor):
    response = client.post(
        "/extract",
        content=b"%PDF-test",
        headers=dict(HEADERS, Host="untrusted.example"),
    )
    assert response.status_code == 400
    assert not extractor


def test_explicit_paddle_selection_is_returned_without_relabelling_native_pdf_text(
    client,
    extractor,
):
    response = client.post(
        "/extract",
        content=b"%PDF-test",
        headers=dict(HEADERS, **{"X-OCR-Engine": "paddle"}),
    )
    assert response.status_code == 200
    assert response.json()["engine"] == "paddle"
    assert response.json()["pages"][0]["method"] == "native"


def test_unknown_engine_choice_is_rejected_without_loading_a_model(client, extractor):
    response = client.post(
        "/extract",
        content=b"%PDF-test",
        headers=dict(HEADERS, **{"X-OCR-Engine": "untrusted;module"}),
    )
    assert response.status_code == 422
    assert response.json() == {"error": "unsupported_engine"}


@pytest.mark.parametrize("declared", ["100", "0"], ids=["declared-size", "stream-size"])
def test_upload_size_is_bounded_even_with_misleading_length(
    client,
    extractor,
    monkeypatch,
    declared,
):
    monkeypatch.setattr(review, "MAX_DOCUMENT_BYTES", 4)
    response = client.post(
        "/extract",
        content=b"12345",
        headers=dict(HEADERS, **{"Content-Length": declared}),
    )
    assert response.status_code == 413
    assert response.json() == {"error": "size_limit"}
    assert not extractor


def test_invalid_type_is_rejected_before_body_processing(client, extractor):
    response = client.post(
        "/extract",
        content=b"synthetic",
        headers=dict(HEADERS, **{"Content-Type": "text/html"}),
    )
    assert response.status_code == 415
    assert not extractor


def test_simultaneous_upload_receives_busy_without_starting_another_job(
    client, extractor
):
    class Busy:
        def locked(self):
            return True

    original = review.extraction_lock
    review.extraction_lock = Busy()
    try:
        response = client.post("/extract", content=b"%PDF-test", headers=HEADERS)
    finally:
        review.extraction_lock = original
    assert response.status_code == 409
    assert not extractor


@pytest.mark.parametrize(
    "known", [True, False], ids=["known-failure", "unexpected-failure"]
)
def test_error_responses_and_logs_never_include_document_contents(
    client,
    monkeypatch,
    caplog,
    known,
):
    def fail(*args, **kwargs):
        if known:
            raise ExtractionError("invalid_document")
        raise RuntimeError("SYNTHETIC PRIVATE 199512345678")

    monkeypatch.setattr(review, "extract_document", fail)
    response = client.post("/extract", content=b"%PDF-test", headers=HEADERS)
    assert response.status_code == (422 if known else 500)
    assert response.json() == {
        "error": "invalid_document" if known else "processing_failed"
    }
    assert "199512345678" not in response.text + caplog.text


def test_full_text_mode_never_calls_the_candidate_field_parser(monkeypatch):
    def unexpected(*args):
        pytest.fail("Full-text review must not select table fields")

    monkeypatch.setattr(pipeline, "parse_fields", unexpected)
    result = pipeline.extract_document(
        b"%PDF-synthetic",
        "application/pdf",
        include_fields=False,
        engine=SimpleNamespace(read_pdf=lambda *args: [TEXT]),
    )
    assert result.fields == {}
    assert "\n".join(line.text for line in result.pages[0].lines) == TEXT


def test_api_has_no_public_docs_or_arbitrary_file_routes(client):
    assert client.get("/docs").status_code == 404
    assert client.get("/openapi.json").status_code == 404
    assert client.get("/sources/private.pdf").status_code == 404
