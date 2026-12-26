"""Tests for embed_query in app/embeddings/embedding_service.py, with a fake embedding client."""

import pytest

from app.embeddings.embedding_service import QUERY_INSTRUCTION, embed_query
from app.embeddings.exceptions import (
    EmbeddingAuthError,
    EmbeddingRateLimitError,
    InvalidEmbeddingError,
)
from tests.helpers import connection_error, make_fake_embedder, status_error


def test_question_is_embedded_as_a_query():

    embedder = make_fake_embedder(vector=[0.1, 0.2, 0.3], dimensions=3)

    vector = embed_query(embedder, "How do I get a TIN?")

    # The question goes through embed_query, not embed_documents, with the retrieval instruction first
    assert vector == [0.1, 0.2, 0.3]
    assert embedder.embedding_model.query_calls == [QUERY_INSTRUCTION + "How do I get a TIN?"]
    assert embedder.embedding_model.document_calls == []


def test_server_error_is_retried():

    embedder = make_fake_embedder(errors=[status_error(503)], max_retries=2)

    vector = embed_query(embedder, "TIN registration")

    assert len(vector) > 0
    assert len(embedder.embedding_model.query_calls) == 2


def test_dropped_connection_is_retried():

    embedder = make_fake_embedder(errors=[connection_error()], max_retries=2)

    vector = embed_query(embedder, "TIN registration")

    assert len(vector) > 0
    assert len(embedder.embedding_model.query_calls) == 2


def test_retries_stop_after_the_limit():

    errors = [status_error(500), status_error(500), status_error(500)]
    embedder = make_fake_embedder(errors=errors, max_retries=2)

    with pytest.raises(Exception, match="500"):
        embed_query(embedder, "TIN registration")

    # One first attempt plus two retries
    assert len(embedder.embedding_model.query_calls) == 3


def test_rejected_key_is_not_retried():

    embedder = make_fake_embedder(errors=[status_error(401)], max_retries=2)

    with pytest.raises(EmbeddingAuthError):
        embed_query(embedder, "TIN registration")

    assert len(embedder.embedding_model.query_calls) == 1


def test_bad_request_is_not_retried():

    embedder = make_fake_embedder(errors=[status_error(400)], max_retries=2)

    with pytest.raises(Exception, match="400"):
        embed_query(embedder, "TIN registration")

    assert len(embedder.embedding_model.query_calls) == 1


@pytest.mark.parametrize("vector", [[], [0.1, float("nan")], [0.1, float("inf")], [0.1, "0.2"]])
def test_unusable_vector_is_rejected(vector):

    embedder = make_fake_embedder(vector=vector, dimensions=2)

    with pytest.raises(InvalidEmbeddingError):
        embed_query(embedder, "TIN registration")


def test_vector_of_another_dimension_is_rejected():

    # A model that returns another size than EMBEDDING_DIMENSIONS must not be compared
    embedder = make_fake_embedder(vector=[0.1, 0.2, 0.3], dimensions=4)

    with pytest.raises(InvalidEmbeddingError, match="dimension 3 does not match 4"):
        embed_query(embedder, "TIN registration")


def test_lasting_rate_limit_raises_its_own_error():

    errors = [status_error(429), status_error(429), status_error(429)]
    embedder = make_fake_embedder(errors=errors, max_retries=2)

    with pytest.raises(EmbeddingRateLimitError, match="429"):
        embed_query(embedder, "TIN registration")

    assert len(embedder.embedding_model.query_calls) == 3
