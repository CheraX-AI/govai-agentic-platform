"""Tests for app/api/extraction.py: the internal extraction route core-service calls.

The OCR engine is a fake; all images and text are synthetic.
"""

import asyncio
import base64
import logging

import pytest
from extraction_fakes import (
    NEW_NIC,
    TODAY,
    FakeOcrEngine,
    make_image,
    make_nic_ocr,
)
from fastapi.testclient import TestClient

from app.agents.extraction_agent.agent import ExtractionAgent
from app.agents.extraction_agent.config import ExtractionSettings
from app.agents.extraction_agent.ports import OcrRejectedError, OcrUnavailableError
from app.agents.extraction_agent.schemas import JPEG_MAGIC
from app.api.config import AgentAPISettings
from app.api.extraction import (
    EXTRACTION_PATH,
    MAX_BODY_BYTES,
    ExtractionRuntime,
    second_ocr_engine,
)
from app.api.main import create_app

TEST_TOKEN = "synthetic-service-token-0123456789abcdef"
AUTH = {"Authorization": f"Bearer {TEST_TOKEN}"}
REQUEST_ID = "extraction-test-1"


# Fakes

class BrokenAgent:
    """An agent whose extract fails with an unexpected error holding synthetic text."""

    def extract(self, document_type, images, seconds_left, request_id=None):

        raise RuntimeError("TEST CITIZEN " + NEW_NIC)


# Builders

def make_settings(document_types=("nic",), max_concurrent=2):

    settings = ExtractionSettings(
        document_types=document_types,
        ocr_engine="tesseract",
        ocr_layout="block",
        deadline_seconds=45,
        max_concurrent=max_concurrent,
        model_alignment=False,
    )

    return settings


def make_agent(error=None):

    engine = FakeOcrEngine(result=make_nic_ocr(), error=error)
    agent = ExtractionAgent(engine, None, today=lambda: TODAY)

    return agent


def make_client(agent=None, settings=None, enabled=True):

    # The chat graph is never called here; extraction is the runtime under test
    runtime = ExtractionRuntime(agent or make_agent(), settings or make_settings()) if enabled else None
    api_settings = AgentAPISettings(auth_mode="bearer", token=TEST_TOKEN)
    client = TestClient(create_app(graph=object(), settings=api_settings, extraction=runtime))

    return client, runtime


def image_json(side="front", media_type="image/jpeg", data=None):

    raw = data if data is not None else make_image(side).data
    item = {"side": side, "media_type": media_type, "data": base64.b64encode(raw).decode("ascii")}

    return item


def nic_body():

    body = {"document_type": "nic", "images": [image_json("front"), image_json("back")]}

    return body


def post(client, body, headers=None):

    response = client.post(EXTRACTION_PATH, json=body, headers={**AUTH, "X-Request-ID": REQUEST_ID, **(headers or {})})

    return response


# Access

def test_requires_the_service_token():

    client, _ = make_client()

    with client:
        missing = client.post(EXTRACTION_PATH, json=nic_body())
        wrong = client.post(EXTRACTION_PATH, json=nic_body(), headers={"Authorization": "Bearer wrong-token"})

    assert missing.status_code == 401
    assert wrong.status_code == 401


def test_disabled_is_404():

    client, _ = make_client(enabled=False)

    with client:
        response = post(client, nic_body())

    assert response.status_code == 404
    assert response.json()["code"] == "not_found"


def test_health_still_works():

    client, _ = make_client()

    with client:
        response = client.get("/health")

    assert response.status_code == 200


# Success

def test_reads_a_nic():

    client, _ = make_client()

    with client:
        response = post(client, nic_body())

    body = response.json()
    assert response.status_code == 200
    assert response.headers["X-Request-ID"] == REQUEST_ID
    assert response.headers["Cache-Control"] == "no-store"
    assert body["version"] == 1
    assert body["document_type"] == "nic"
    assert body["nic_format"] == "new"
    assert body["fields"]["nic_number"]["value"] == NEW_NIC
    assert body["fields"]["date_of_birth"]["value"] == "1990-05-16"


# Refused requests

@pytest.mark.parametrize(
    "body",
    [
        {"document_type": "nic", "images": [{**image_json(), "data": "!!!!"}]},
        {"document_type": "nic", "images": [image_json(media_type="image/png")]},
        {"document_type": "nic", "images": [image_json()], "citizen": "someone"},
        {"document_type": "passport", "images": [image_json()]},
        {"document_type": "nic", "images": []},
        {"document_type": "nic", "images": [image_json("front"), image_json("front")]},
        {"document_type": "nic", "images": [image_json("back")]},
    ],
)
def test_invalid_requests_are_400(body):

    client, _ = make_client()

    with client:
        response = post(client, body)

    assert response.status_code == 400
    assert response.json()["code"] == "invalid_request"


def test_not_json_is_400():

    client, _ = make_client()

    with client:
        response = client.post(EXTRACTION_PATH, content=b"not json", headers={**AUTH, "Content-Type": "application/json"})

    assert response.status_code == 400


def test_document_type_switched_off():

    client, _ = make_client()
    body = {"document_type": "birth_certificate", "images": [image_json()]}

    with client:
        response = post(client, body)

    assert response.status_code == 400
    assert response.json()["code"] == "document_type_disabled"


def test_declared_too_large_is_413():

    client, _ = make_client()

    with client:
        response = client.post(
            EXTRACTION_PATH,
            content=b"{}",
            headers={**AUTH, "Content-Type": "application/json", "Content-Length": str(MAX_BODY_BYTES + 1)},
        )

    assert response.status_code == 413
    assert response.json()["code"] == "image_too_large"


def test_streamed_too_large_is_413():

    client, _ = make_client()
    oversized = JPEG_MAGIC + b"0" * (MAX_BODY_BYTES // 2 + 10)
    body = {"document_type": "nic", "images": [image_json(data=oversized), image_json("back", data=oversized)]}

    with client:
        response = post(client, body)

    assert response.status_code == 413


# OCR outcomes

def test_unreadable_image_is_422():

    client, _ = make_client(agent=make_agent(error=OcrRejectedError("OCR engine could not read the image")))

    with client:
        response = post(client, nic_body())

    assert response.status_code == 422
    assert response.json()["code"] == "ocr_rejected"


def test_engine_down_is_503():

    client, _ = make_client(agent=make_agent(error=OcrUnavailableError("OCR engine unavailable")))

    with client:
        response = post(client, nic_body())

    assert response.status_code == 503
    assert response.json()["code"] == "extraction_unavailable"


def test_busy_is_503():

    client, runtime = make_client()
    runtime.slots = asyncio.Semaphore(0)

    with client:
        response = post(client, nic_body())

    assert response.status_code == 503
    assert response.json()["code"] == "extraction_busy"


def test_unexpected_error_is_500_without_text():

    client, _ = make_client(agent=BrokenAgent())

    with client:
        response = post(client, nic_body())

    assert response.status_code == 500
    assert response.json()["code"] == "extraction_failed"
    assert NEW_NIC not in response.text


# Privacy

def test_logs_hold_no_values(caplog):

    client, _ = make_client()

    with caplog.at_level(logging.DEBUG):
        with client:
            post(client, nic_body())
            post(client, {"document_type": "nic", "images": [{**image_json(), "data": "!!!!"}]})
        client_broken, _ = make_client(agent=BrokenAgent())
        with client_broken:
            post(client_broken, nic_body())

    encoded = image_json()["data"]
    for record in caplog.records:
        text = record.getMessage() + " " + str(record.__dict__)
        assert NEW_NIC not in text
        assert "TEST CITIZEN" not in text
        assert encoded not in text


def test_second_reading_uses_sparse_tesseract():

    def settings(engine, layout):
        return ExtractionSettings(
            document_types=("nic",), ocr_engine=engine, ocr_layout=layout,
            deadline_seconds=45, max_concurrent=1, model_alignment=False,
        )

    second = second_ocr_engine(settings("tesseract", "block"))

    assert second.engine == "tesseract"
    assert second.layout == "sparse"
    assert second_ocr_engine(settings("tesseract", "sparse")) is None
    assert second_ocr_engine(settings("paddle", "block")) is None
