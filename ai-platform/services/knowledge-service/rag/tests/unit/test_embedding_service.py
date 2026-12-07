"""Tests for app/embeddings/embedding_service.py with a fake client; no request reaches Azure.

Failures use real openai error objects (status_error), so retries and the
rejected-key handling are checked against what the real client raises.
"""

import pytest
from langchain_openai import OpenAIEmbeddings

from app.embeddings import embedding_service
from app.embeddings.config import load_settings
from app.embeddings.embedding_service import (
    create_embedder,
    embed_chunks,
    embed_document,
    embedding_text,
)
from app.embeddings.exceptions import EmbeddingAuthError
from app.embeddings.validators import validate_chunks
from tests.helpers import (
    TEST_ENDPOINT,
    chunk_ids,
    make_chunk_records,
    make_env,
    make_fake_embedder,
    status_error,
)

# Helper functions


def load_test_chunks(records):

    # Check the records and turn them into Chunk objects, as the pipeline does

    chunks = validate_chunks(records, "test.pdf")

    return chunks


def batch_sizes(embedder):

    # How many texts the fake client received in each request

    sizes = []
    for texts in embedder.embedding_model.document_calls:
        sizes.append(len(texts))

    return sizes


# Azure OpenAI client


def test_create_embedder_uses_the_env_settings():

    # Creating the client does not call the API

    embedder = create_embedder(load_settings(make_env()))
    client = embedder.embedding_model

    assert isinstance(client, OpenAIEmbeddings)
    assert client.model == "text-embedding-3-small"
    assert client.openai_api_base == TEST_ENDPOINT
    assert client.chunk_size == 20


def test_client_never_retries_or_splits_on_its_own():

    # call_with_retry owns the retries; text is sent as it is, with no tokenizer download

    client = create_embedder(load_settings(make_env())).embedding_model

    assert client.max_retries == 0
    assert client.check_embedding_ctx_length is False


# Embedding in batches


def test_chunks_are_embedded_in_batches():

    # Five chunks with batch size 2 are sent in three requests

    chunks = load_test_chunks(make_chunk_records(5))
    embedder = make_fake_embedder(batch_size=2)

    result = embed_chunks(chunks, embedder)

    assert batch_sizes(embedder) == [2, 2, 1]
    assert result.failed == []
    assert result.auth_failed is False

    # Each embedding keeps its chunk ID, text, and metadata, in order

    assert chunk_ids(result.embedded) == chunk_ids(chunks)
    for embedded, chunk in zip(result.embedded, chunks):
        assert embedded.text == chunk.text
        assert embedded.metadata == chunk.metadata


def test_no_chunks_means_no_calls():

    embedder = make_fake_embedder()

    result = embed_chunks([], embedder)

    assert result.embedded == []
    assert result.failed == []
    assert embedder.embedding_model.document_calls == []


def test_rejected_batch_keeps_the_other_batches():

    # Azure rejects only the middle chunk (400); batch size 1 isolates it

    chunks = load_test_chunks(make_chunk_records(3))
    embedder = make_fake_embedder(
        errors=[None, status_error(400, "input too long"), None], batch_size=1
    )

    result = embed_chunks(chunks, embedder)

    assert chunk_ids(result.embedded) == ["doc001:0", "doc001:2"]
    assert len(result.failed) == 1
    assert result.failed[0].chunk_ids == ["doc001:1"]
    assert "400" in result.failed[0].message
    assert result.auth_failed is False


def test_server_error_is_retried_for_a_batch(monkeypatch):

    # A 503 on the first attempt succeeds on the retry, after one wait

    delays = []
    monkeypatch.setattr(embedding_service.time, "sleep", delays.append)
    chunks = load_test_chunks(make_chunk_records(2))
    embedder = make_fake_embedder(
        errors=[status_error(503)], batch_size=2, max_retries=2
    )

    result = embed_chunks(chunks, embedder)

    assert chunk_ids(result.embedded) == ["doc001:0", "doc001:1"]
    assert len(delays) == 1


# Authentication


def test_rejected_key_stops_every_batch():

    # Azure rejects the key on the first batch, so no further batch is sent

    chunks = load_test_chunks(make_chunk_records(4))
    embedder = make_fake_embedder(
        errors=[status_error(401, "invalid api key")], batch_size=2
    )

    result = embed_chunks(chunks, embedder)

    assert result.auth_failed is True
    assert result.embedded == []
    assert result.failed[0].chunk_ids == [
        "doc001:0",
        "doc001:1",
        "doc001:2",
        "doc001:3",
    ]
    assert result.failed[0].error_type == "EmbeddingAuthError"
    assert "401" in result.failed[0].message
    assert len(embedder.embedding_model.document_calls) == 1


def test_rejected_key_is_not_retried(monkeypatch):

    # Record any retry wait instead of sleeping; a rejected key must cause none

    delays = []
    monkeypatch.setattr(embedding_service.time, "sleep", delays.append)
    chunks = load_test_chunks(make_chunk_records(2))

    embed_chunks(chunks, make_fake_embedder(errors=[status_error(403)], max_retries=3))

    assert delays == []


# Embedding a document


def test_embed_document_keeps_every_chunk_in_order():

    chunks = load_test_chunks(make_chunk_records(3))
    embedder = make_fake_embedder()

    result = embed_document(chunks, embedder)

    assert result.document_id == "doc001"
    assert result.embedded_count == 3
    assert result.failed == []

    # The embeddings record the model and keep every chunk in order

    embeddings = result.embeddings

    assert embeddings.document_id == "doc001"
    assert embeddings.model == embedder.settings.model
    assert embeddings.dimension == len(embeddings.records[0].embedding)
    assert chunk_ids(embeddings.records) == ["doc001:0", "doc001:1", "doc001:2"]
    assert embeddings.records[0].metadata["service_id"] == "TIN_REGISTRATION"


def test_rejected_chunks_are_listed_and_left_out():

    # Azure rejects every chunk

    chunks = load_test_chunks(make_chunk_records(2))
    embedder = make_fake_embedder(
        errors=[status_error(400), status_error(400)], batch_size=1
    )

    result = embed_document(chunks, embedder)

    assert result.embeddings is None
    assert result.embedded_count == 0
    assert result.failed_chunk_ids == ["doc001:0", "doc001:1"]


def test_rejected_key_raises_for_the_document():

    # Azure rejects the key: the caller stops embedding the other documents

    chunks = load_test_chunks(make_chunk_records(2))

    with pytest.raises(EmbeddingAuthError, match="401"):
        embed_document(chunks, make_fake_embedder(errors=[status_error(401)]))


# Document title context


def test_embedding_text_puts_the_title_first():

    # With a title, Azure receives the title and then the chunk text

    records = make_chunk_records(1)
    records[0]["metadata"]["document_title"] = "Obtaining a TIN"
    chunk = load_test_chunks(records)[0]

    assert (
        embedding_text(chunk)
        == "Obtaining a TIN\n\nTIN registration step 0 for taxpayers."
    )


def test_embedding_text_without_a_title_is_the_chunk_text():

    chunk = load_test_chunks(make_chunk_records(1))[0]

    assert embedding_text(chunk) == "TIN registration step 0 for taxpayers."


def test_title_is_used_for_the_vector_but_not_stored_in_the_text():

    records = make_chunk_records(1)
    records[0]["metadata"]["document_title"] = "Obtaining a TIN"
    embedder = make_fake_embedder()

    result = embed_document(load_test_chunks(records), embedder)

    # The client received the title; the stored text is the chunk text and the title stays in the
    # metadata

    assert embedder.embedding_model.document_calls == [
        ["Obtaining a TIN\n\nTIN registration step 0 for taxpayers."]
    ]
    record = result.embeddings.records[0]
    assert record.text == "TIN registration step 0 for taxpayers."
    assert record.metadata["document_title"] == "Obtaining a TIN"
