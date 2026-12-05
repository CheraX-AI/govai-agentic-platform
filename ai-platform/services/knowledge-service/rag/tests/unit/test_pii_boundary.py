"""Intercept serialized NVIDIA SDK requests; never contact NVIDIA."""

import json

import pytest
import requests
from langchain_nvidia_ai_endpoints import NVIDIAEmbeddings

from app.embeddings.config import EmbeddingSettings
from app.embeddings.embedding_service import (
    Chunk,
    Embedder,
    embed_document,
    embed_query,
)
from app.embeddings.exceptions import EmbeddingError
from tests.helpers import TEST_NVIDIA_KEY

PERSONAL = "199512345678 N1234567 0771234567 synthetic@example.test"


# Intercept Session.send after the real SDK has built a PreparedRequest.
# The API key below is synthetic, and every URL must be the stubbed test origin.


def stub_nvidia(monkeypatch, fail_first=False, always_fail=False):
    payloads = []

    def send(session, request, **kwargs):
        assert request.url.startswith("https://synthetic.test/v1/")
        response = requests.Response()
        response.request = request
        response.url = request.url
        response.status_code = 200
        response.headers["Content-Type"] = "application/json"
        if request.method == "GET":
            body = {"data": [{"id": "synthetic-embedding", "object": "model"}]}
        else:
            payload = json.loads(request.body)
            payloads.append(payload)
            body = {
                "data": [
                    {"index": i, "embedding": [0.1, 0.2, 0.3]}
                    for i, _ in enumerate(payload["input"])
                ]
            }
            if always_fail or (fail_first and len(payloads) == 1):
                response.status_code = 503 if fail_first else 400
                body = {"detail": PERSONAL}
        response._content = json.dumps(body).encode()
        return response

    monkeypatch.setattr(requests.Session, "send", send)
    model = NVIDIAEmbeddings(
        model="synthetic-embedding",
        api_key=TEST_NVIDIA_KEY,
        base_url="https://synthetic.test/v1",
        max_batch_size=2,
    )
    settings = EmbeddingSettings(
        api_key=TEST_NVIDIA_KEY,
        model="synthetic-embedding",
        batch_size=2,
        max_retries=1,
        retry_delay_seconds=0,
        truncate="NONE",
    )
    return Embedder(embedding_model=model, settings=settings), payloads


@pytest.mark.parametrize("passage", [False, True], ids=["query", "document-and-title"])
def test_actual_nvidia_payload_masks_queries_passages_and_titles(monkeypatch, passage):
    embedder, payloads = stub_nvidia(monkeypatch)
    if passage:
        chunk = Chunk(
            chunk_id="synthetic:0",
            text="Guidance " + PERSONAL,
            metadata={"document_id": "synthetic", "document_title": PERSONAL},
        )
        result = embed_document([chunk], embedder)
        assert result.embedded_count == 1
        assert chunk.text.endswith(PERSONAL)
    else:
        assert embed_query(embedder, "මගේ / எனது document " + PERSONAL) == [
            0.1,
            0.2,
            0.3,
        ]
    serialized = json.dumps(payloads)
    assert payloads
    assert all(original not in serialized for original in PERSONAL.split())
    assert all(
        token in serialized for token in ("[NIC]", "[PASSPORT]", "[PHONE]", "[EMAIL]")
    )


def test_retry_reuses_only_masked_request_and_errors_are_private(monkeypatch, caplog):
    embedder, payloads = stub_nvidia(monkeypatch, fail_first=True)
    embed_query(embedder, PERSONAL)
    assert len(payloads) == 2
    assert payloads[0] == payloads[1]
    assert all(original not in json.dumps(payloads) for original in PERSONAL.split())
    assert all(original not in caplog.text for original in PERSONAL.split())

    embedder, _ = stub_nvidia(monkeypatch, always_fail=True)
    with pytest.raises(EmbeddingError) as failure:
        embed_query(embedder, PERSONAL)
    assert all(original not in str(failure.value) for original in PERSONAL.split())
