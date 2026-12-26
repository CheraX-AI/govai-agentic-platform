"""Embed chunks and questions with Cloudflare Workers AI: batching, retries, and the package's public API."""

import logging
import time

from govai_privacy import mask_data

from app.embeddings.config import EmbeddingSettings, load_settings
from app.embeddings.exceptions import (
    RATE_LIMIT_STATUS_CODE,
    EmbeddingAuthError,
    EmbeddingConfigError,
    EmbeddingError,
    EmbeddingRateLimitError,
    InvalidChunkError,
    InvalidEmbeddingError,
    format_validation_error,
    get_status_code,
    is_auth_error,
    is_retryable,
    retry_after_seconds,
    short_message,
)
from app.embeddings.models import (
    Chunk,
    DocumentEmbeddingResult,
    DocumentEmbeddings,
    EmbeddedChunk,
    Embedder,
    EmbeddingResult,
    FailedBatch,
    VectorStoreBatch,
)
from app.embeddings.storage import to_vector_store_batch
from app.embeddings.validators import (
    METADATA_VALUE_TYPES,
    validate_chunks,
    validate_vectors,
)

logger = logging.getLogger(__name__)

# Seconds to wait for one embedding request before it counts as a timeout

REQUEST_TIMEOUT_SECONDS = 30

# Longest wait before one retry, even when Retry-After asks for more

MAX_RETRY_DELAY_SECONDS = 60

# Qwen3-Embedding retrieves better when questions carry this instruction; documents stay plain

QUERY_INSTRUCTION = (
    "Instruct: Given a web search query, retrieve relevant passages that answer the query\nQuery: "
)

# Public API; existing imports from embedding_service and app.embeddings use these names

__all__ = [
    "METADATA_VALUE_TYPES",
    "Chunk",
    "DocumentEmbeddingResult",
    "DocumentEmbeddings",
    "EmbeddedChunk",
    "Embedder",
    "EmbeddingAuthError",
    "EmbeddingConfigError",
    "EmbeddingError",
    "EmbeddingRateLimitError",
    "EmbeddingResult",
    "EmbeddingSettings",
    "FailedBatch",
    "InvalidChunkError",
    "InvalidEmbeddingError",
    "VectorStoreBatch",
    "create_embedder",
    "embed_chunks",
    "embed_document",
    "embed_query",
    "format_validation_error",
    "load_settings",
    "to_vector_store_batch",
    "validate_chunks",
]


# Public functions


def create_embedder(settings):
    """Create the embedding client for the OpenAI-compatible endpoint in the settings."""

    # Imported here so the client library loads only when embeddings are used

    from langchain_openai import OpenAIEmbeddings

    # Build the client; creating it does not call the API

    embedding_model = OpenAIEmbeddings(

        # No dimensions parameter is sent; the model's own size is checked on every vector

        model=settings.model,
        base_url=settings.endpoint,
        api_key=settings.api_key.get_secret_value(),
        chunk_size=settings.batch_size,
        timeout=REQUEST_TIMEOUT_SECONDS,

        # call_with_retry does the retries, so the client never retries on its own

        max_retries=0,

        # Send the text as it is: no tokenizer download and no splitting by the client

        check_embedding_ctx_length=False,
    )

    # Keep the client together with its settings

    embedder = Embedder(embedding_model=embedding_model, settings=settings)

    return embedder


def embed_chunks(chunks, embedder, on_progress=None):
    """Embed chunks in batches.

    A failed batch is recorded and the remaining batches continue, so one bad
    batch never discards the chunks that were embedded successfully. After an
    authentication failure or a lasting rate limit the remaining chunks are
    marked failed without calling the API again.

    on_progress(done, total), when given, is called after each batch.
    """

    settings = embedder.settings
    result = EmbeddingResult()

    for start in range(0, len(chunks), settings.batch_size):

        # Take the next batch of chunks

        batch = chunks[start : start + settings.batch_size]
        chunk_ids = []
        texts = []
        for chunk in batch:
            chunk_ids.append(chunk.chunk_id)
            texts.append(embedding_text(chunk))

        try:

            # Send the batch to the embedding API

            vectors = embed_with_retry(embedder, texts)

            # Check the vectors; each must have the configured dimension

            validate_vectors(vectors, len(batch), settings.dimensions)

        except EmbeddingAuthError as error:

            # The key is wrong or expired: mark every remaining chunk failed and stop

            remaining_ids = []
            for chunk in chunks[start:]:
                remaining_ids.append(chunk.chunk_id)
            result.failed.append(failed_batch(remaining_ids, error))
            result.auth_failed = True
            logger.error(
                "embedding stopped: authentication failed",
                extra={"chunks": len(remaining_ids)},
            )
            break

        except EmbeddingRateLimitError as error:

            # Still limited after the retries (e.g. daily allowance used up): stop spending requests

            remaining_ids = []
            for chunk in chunks[start:]:
                remaining_ids.append(chunk.chunk_id)
            result.failed.append(failed_batch(remaining_ids, error))
            result.rate_limited = True
            logger.error(
                "embedding stopped: rate limited",
                extra={"chunks": len(remaining_ids)},
            )
            break

        except Exception as error:  # noqa: BLE001

            # Contain provider failures within the safe batch/retry error contract.
            # Any other error only fails this batch

            result.failed.append(failed_batch(chunk_ids, error))
            logger.warning(
                "embedding batch failed",
                extra={"chunks": len(chunk_ids), "error_type": type(error).__name__},
            )
            if on_progress is not None:
                on_progress(start + len(batch), len(chunks))
            continue

        if on_progress is not None:
            on_progress(start + len(batch), len(chunks))

        # Keep each vector with its chunk ID, text, and metadata

        for chunk, vector in zip(batch, vectors):
            result.embedded.append(
                EmbeddedChunk(
                    chunk_id=chunk.chunk_id,
                    text=chunk.text,
                    embedding=vector,
                    metadata=chunk.metadata,
                )
            )

    # Log a summary without chunk text

    logger.info(
        "chunks embedded",
        extra={
            "embedded": len(result.embedded),
            "failed": len(chunks) - len(result.embedded),
        },
    )

    return result


def embed_query(embedder, question):
    """Embed one search question with the same model and settings as the documents.

    A question and the document chunks come from the same model, so their
    vectors can be compared.

    Raises EmbeddingAuthError when the key is rejected, InvalidEmbeddingError
    for an unusable vector, and EmbeddingError for other failures.
    """

    # Send the question to the embedding API, retrying errors a later attempt can fix

    vector = call_with_retry(
        embedder.embedding_model.embed_query,
        QUERY_INSTRUCTION + question,
        embedder.settings,
    )

    # Check the vector like a batch of one, with the configured dimension

    validate_vectors([vector], 1, embedder.settings.dimensions)

    return vector


def embed_document(chunks, embedder, on_progress=None):
    """Embed one document's chunks and return its DocumentEmbeddingResult.

    A failed batch is recorded and the other batches are kept. Nothing is saved
    to disk: the embeddings go straight to the vector store. Raises
    EmbeddingAuthError when the key is rejected and EmbeddingRateLimitError
    when rate limited, so the caller can stop.
    """

    settings = embedder.settings
    document_id = chunks[0].metadata["document_id"]

    # Embed the chunks in batches, in chunk order

    result = embed_chunks(chunks, embedder, on_progress)

    # A rejected key fails every document the same way, so stop here

    if result.auth_failed:
        raise EmbeddingAuthError(result.failed[-1].message)

    # A lasting rate limit fails the next documents too, so stop here as well

    if result.rate_limited:
        raise EmbeddingRateLimitError(result.failed[-1].message)

    # Keep the embedded chunks together with the model that made them

    embeddings = None
    if result.embedded:
        embeddings = DocumentEmbeddings(
            document_id=document_id,
            model=settings.model,
            dimension=settings.dimensions,
            records=result.embedded,
        )

    document_result = DocumentEmbeddingResult(
        document_id=document_id,
        embeddings=embeddings,
        failed=result.failed,
    )

    return document_result


# Helper functions


def embed_with_retry(embedder, texts):

    # Embed the document texts

    vectors = call_with_retry(
        embedder.embedding_model.embed_documents, texts, embedder.settings
    )

    return vectors


def call_with_retry(embed, inputs, settings):
    """Call the embedding API, retrying only errors that a later attempt can fix."""

    # Mask once before the first attempt. Retries reuse only this safe copy.
    # This covers queries and ingestion passages, including their title prefix.

    inputs = mask_data(inputs)

    for attempt in range(settings.max_retries + 1):
        try:

            # Send the inputs to the embedding API

            vectors = embed(inputs)

        except Exception as error:  # noqa: BLE001

            # Read the HTTP status, when the error has one

            status_code = get_status_code(error)

            # A rejected key fails every batch the same way

            if is_auth_error(status_code):
                raise EmbeddingAuthError(
                    short_message(error), status_code=status_code
                ) from None

            # Give up on errors a retry cannot fix

            if not is_retryable(status_code, error):
                raise EmbeddingError(
                    short_message(error), status_code=status_code
                ) from None

            # Retries used up: a rate limit gets its own error so callers can stop

            if attempt == settings.max_retries:
                if status_code == RATE_LIMIT_STATUS_CODE:
                    raise EmbeddingRateLimitError(
                        short_message(error), status_code=status_code
                    ) from None
                raise EmbeddingError(
                    short_message(error), status_code=status_code
                ) from None

            # Wait as Retry-After asks, else longer after each attempt, never over the cap

            delay = retry_after_seconds(error)
            if delay is None:
                delay = settings.retry_delay_seconds * (2**attempt)
            delay = min(delay, MAX_RETRY_DELAY_SECONDS)
            logger.warning(
                "embedding request failed; retrying",
                extra={
                    "attempt": attempt + 1,
                    "status_code": status_code,
                    "delay_seconds": delay,
                },
            )
            time.sleep(delay)
            continue

        return vectors

    # Not reached: the last attempt either returns or raises

    raise AssertionError("retry loop ended without a result")


def embedding_text(chunk):
    """The text sent to the embedding API for a chunk: its document title, then the chunk text.

    A chunk deep in a document often does not repeat what the document is about,
    e.g. a page listing company forms never says "TIN". The title gives every
    vector that context. Only the vector uses it; the stored text stays unchanged.
    """

    # Without a title, the chunk text is embedded as it is

    title = chunk.metadata.get("document_title")
    if not title:
        return chunk.text

    # Put the title on its own line before the chunk text

    text = f"{title}\n\n{chunk.text}"

    return text


def failed_batch(chunk_ids, error):

    # Record which chunks failed and why, with a short error message

    batch = FailedBatch(
        chunk_ids=chunk_ids,
        error_type=type(error).__name__,
        message=short_message(error),
    )

    return batch
