"""Intercept serialized embedding SDK requests; never contact an external provider."""

import json
from pathlib import Path

import httpx2
import pytest
from langchain_openai import OpenAIEmbeddings

from app.embeddings.config import EmbeddingSettings
from app.embeddings.embedding_service import (
    Chunk,
    Embedder,
    embed_document,
    embed_query,
)
from app.embeddings.exceptions import EmbeddingError
from tests.helpers import TEST_API_KEY

PERSONAL = "199512345678 N1234567 0771234567 synthetic@example.test"
FIXTURES = json.loads(
    (Path(__file__).resolve().parents[5] / "shared/safety_cases.json").read_text(
        encoding="utf-8"
    )
)


# Intercept HTTP after the real SDK has serialized its request.
# The API key below is synthetic, and every URL must be the stubbed test origin.


def stub_provider(fail_first=False, always_fail=False):
    payloads = []

    def receive(request):
        assert str(request.url).startswith("https://synthetic.test/ai/v1/")
        payload = json.loads(request.content)
        payloads.append(payload)
        if always_fail or (fail_first and len(payloads) == 1):
            return httpx2.Response(
                503 if fail_first else 400, json={"error": {"message": PERSONAL}}
            )
        return httpx2.Response(
            200,
            json={
                "data": [
                    {"index": i, "embedding": [0.1, 0.2, 0.3]}
                    for i, _ in enumerate(payload["input"])
                ]
            },
        )

    transport = httpx2.MockTransport(receive)
    model = OpenAIEmbeddings(
        model="synthetic-embedding",
        api_key=TEST_API_KEY,
        base_url="https://synthetic.test/ai/v1",
        chunk_size=2,
        max_retries=0,
        check_embedding_ctx_length=False,
        http_client=httpx2.Client(transport=transport),
        http_async_client=httpx2.AsyncClient(transport=transport),
    )
    settings = EmbeddingSettings(
        endpoint="https://synthetic.test/ai/v1",
        api_key=TEST_API_KEY,
        model="synthetic-embedding",
        dimensions=3,
        batch_size=2,
        max_retries=1,
        retry_delay_seconds=0,
    )
    return Embedder(embedding_model=model, settings=settings), payloads


@pytest.mark.parametrize("passage", [False, True], ids=["query", "document-and-title"])
def test_actual_provider_payload_masks_queries_passages_and_titles(passage):
    embedder, payloads = stub_provider()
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


@pytest.mark.parametrize("case", FIXTURES["cases"], ids=lambda case: case["id"])
@pytest.mark.parametrize("passage", [False, True], ids=["query", "passage-and-title"])
def test_versioned_language_cases_reach_actual_embedding_payload_safely(case, passage):
    embedder, payloads = stub_provider()
    if passage:
        chunk = Chunk(
            chunk_id="synthetic:0",
            text=case["text"],
            metadata={"document_id": "synthetic", "document_title": case["text"]},
        )
        assert embed_document([chunk], embedder).embedded_count == 1
    else:
        embed_query(embedder, case["text"])
    wire = json.dumps(payloads, ensure_ascii=False)
    assert payloads, "No embedding request was intercepted"
    assert all(value not in wire for value in case["originals"]), (
        "PII reached embedding payload"
    )
    assert all(value in wire for value in case["placeholders"]), (
        "Expected typed masking missing"
    )
    if not case["originals"]:
        assert case["text"] in wire, "Ordinary guidance changed unexpectedly"


def test_retry_reuses_only_masked_request_and_errors_are_private(caplog):
    embedder, payloads = stub_provider(fail_first=True)
    embed_query(embedder, PERSONAL)
    assert len(payloads) == 2
    assert payloads[0] == payloads[1]
    assert all(original not in json.dumps(payloads) for original in PERSONAL.split())
    assert all(original not in caplog.text for original in PERSONAL.split())

    embedder, _ = stub_provider(always_fail=True)
    with pytest.raises(EmbeddingError) as failure:
        embed_query(embedder, PERSONAL)
    assert all(original not in str(failure.value) for original in PERSONAL.split())
