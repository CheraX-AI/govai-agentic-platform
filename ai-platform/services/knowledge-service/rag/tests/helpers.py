"""Shared test helpers: the real Azure OpenAI embedder from rag/.env, fakes, and test data builders.

Unit tests use the fake client and never call Azure. Integration tests that need
the real API use the settings in rag/.env and are skipped with a clear reason
when they are missing; they send only the short synthetic sentences built here.
"""


import httpx
import openai
import pytest
from dotenv import dotenv_values
from langchain_core.embeddings import Embeddings
from pydantic import SecretStr

from app.embeddings import (
    DocumentEmbeddings,
    EmbeddedChunk,
    Embedder,
    EmbeddingConfigError,
    EmbeddingSettings,
    create_embedder,
    load_settings,
)
from app.embeddings.config import ENV_FILE, REQUIRED_VARIABLES

# Settings accept this key, but it is not a real key: Azure rejects it with 401
TEST_API_KEY = "azure-test-key-not-real-1234"

# A valid Azure v1 endpoint shape; unit tests never send a request to it
TEST_ENDPOINT = "https://govai-test.openai.azure.com/openai/v1"

# Model name used in test data that never reaches Azure
TEST_MODEL = "test-model"

# Vector size used in test data that never reaches Azure
DIMENSION = 8

# About 14,000 tokens; text-embedding-3 models reject inputs over 8,191 tokens with a 400 error
TOO_LONG_TEXT = "TIN registration requires a completed form. " * 2000

# Chunks on different topics, for checking that search finds the right one
TOPIC_TEXTS = [
    "A Taxpayer Identification Number (TIN) is required to register as a taxpayer.",
    "Applicants must submit a copy of their national identity card.",
    "The museum is open on weekends and closed on public holidays.",
]


# Real Azure OpenAI

def real_settings(**overrides):
    """The settings from rag/.env, with some values replaced. Skips the test when they are missing."""

    # Load the real settings; without them the test cannot reach Azure
    try:
        settings = load_settings()
    except EmbeddingConfigError as error:
        pytest.skip(f"real Azure OpenAI settings are not available in rag/.env ({error})")

    # Replace the values the test needs, such as a small batch size
    settings = settings.model_copy(update=overrides)

    return settings


def make_embedder(**overrides):

    # The real Azure OpenAI client, built from the settings in rag/.env
    embedder = create_embedder(real_settings(**overrides))

    return embedder


def make_invalid_key_embedder(**overrides):

    # The real Azure OpenAI client with a key Azure rejects; any API call fails with 401
    overrides["api_key"] = SecretStr(TEST_API_KEY)
    embedder = make_embedder(**overrides)

    return embedder


# Fake Azure OpenAI, for tests that must not call the API

def status_error(status_code, message="request failed"):
    """An openai.APIStatusError with the given HTTP status, as the real client raises it."""

    # The client builds its errors from the HTTP response, so a response is needed
    request = httpx.Request("POST", f"{TEST_ENDPOINT}/embeddings")
    response = httpx.Response(status_code, request=request)
    error = openai.APIStatusError(f"Error code: {status_code} - {message}", response=response, body=None)

    return error


def connection_error():

    # A dropped connection, as the real client raises it
    error = openai.APIConnectionError(request=httpx.Request("POST", f"{TEST_ENDPOINT}/embeddings"))

    return error


class FakeEmbeddings(Embeddings):
    """Returns a fixed vector and records each call.

    errors is a queue shared by both methods: each call takes the next entry and
    raises it, or succeeds when the entry is None or the queue is empty.
    """

    def __init__(self, vector=None, errors=()):

        self.vector = vector if vector is not None else [1.0] + [0.0] * (DIMENSION - 1)
        self.errors = list(errors)
        self.query_calls = []
        self.document_calls = []

    def embed_query(self, text):

        # Fail with the next queued error, then return the vector
        self.query_calls.append(text)
        self.raise_next_error()

        return self.vector

    def embed_documents(self, texts):

        # Fail with the next queued error, then return one vector per text
        self.document_calls.append(texts)
        self.raise_next_error()
        vectors = []
        for _ in texts:
            vectors.append(self.vector)

        return vectors

    def raise_next_error(self):

        # None in the queue lets that call succeed
        if self.errors:
            error = self.errors.pop(0)
            if error is not None:
                raise error


def make_fake_embedder(vector=None, errors=(), **overrides):

    # The fake client with valid settings; retries wait 0 seconds
    embedder = Embedder(embedding_model=FakeEmbeddings(vector, errors), settings=make_settings(**overrides))

    return embedder


def write_real_env_file(path, **overrides):

    # Copy the real settings from rag/.env into another .env file, with some values replaced
    real_settings()
    values = {}
    real_values = dotenv_values(ENV_FILE)
    for name in REQUIRED_VARIABLES:
        values[name] = real_values.get(name, "")
    values.update(overrides)

    env_file = write_env_file(path, values)

    return env_file


# Settings data

def make_settings(**overrides):

    # Valid settings for code that does not call Azure
    values = {
        "endpoint": TEST_ENDPOINT,
        "api_key": TEST_API_KEY,
        "model": TEST_MODEL,
        "batch_size": 2,
        "max_retries": 2,
        "retry_delay_seconds": 0,
    }
    values.update(overrides)

    settings = EmbeddingSettings(**values)

    return settings


def make_env(**overrides):
    """A complete, valid set of .env values, with some replaced by overrides."""

    values = {
        "AZURE_OPENAI_ENDPOINT": TEST_ENDPOINT,
        "AZURE_OPENAI_API_KEY": TEST_API_KEY,
        "EMBEDDING_MODEL": "text-embedding-3-small",
        "EMBEDDING_BATCH_SIZE": "20",
        "EMBEDDING_MAX_RETRIES": "3",
        "EMBEDDING_RETRY_DELAY_SECONDS": "0.5",
    }
    values.update(overrides)

    return values


def storage_env_values(settings, **overrides):
    """The storage settings in .env format, with some values replaced by overrides."""

    values = {
        "OBJECT_STORAGE_ENDPOINT": settings.endpoint,
        "OBJECT_STORAGE_BUCKET": settings.bucket,
        "OBJECT_STORAGE_REGION": settings.region,
        "OBJECT_STORAGE_ACCESS_KEY": settings.access_key.get_secret_value(),
        "OBJECT_STORAGE_SECRET_KEY": settings.secret_key.get_secret_value(),
    }
    values.update(overrides)

    return values


def chroma_env_values(settings, **overrides):
    """The ChromaDB settings in .env format, with some values replaced by overrides."""

    values = {
        "CHROMA_HOST": settings.host,
        "CHROMA_PORT": str(settings.port),
        "CHROMA_COLLECTION": settings.collection,
    }
    values.update(overrides)

    return values


def write_env_file(path, values):

    # Write the values in .env format
    lines = []
    for name, value in values.items():
        lines.append(f"{name}={value}")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")

    return path


# Chunk and embeddings data

def make_chunk_records(count, document_id="doc001"):

    # Records in the same shape as chunker.to_chunk_records()
    records = []
    for index in range(count):
        records.append(
            {
                "chunk_id": f"{document_id}:{index}",
                "text": f"TIN registration step {index} for taxpayers.",
                "metadata": {
                    "document_id": document_id,
                    "department_id": "IRD",
                    "service_id": "TIN_REGISTRATION",
                    "document_type": "service_guideline",
                    "page_number": 1,
                    "chunk_index": index,
                    "chunk_id": f"{document_id}:{index}",
                },
            }
        )

    return records


def topic_records():

    # Three chunks whose texts are TOPIC_TEXTS
    records = make_chunk_records(len(TOPIC_TEXTS))
    for record, text in zip(records, TOPIC_TEXTS):
        record["text"] = text

    return records


def make_document_embeddings(count, model=TEST_MODEL, dimension=DIMENSION):

    # Build a document's embeddings whose records follow make_chunk_records
    records = []
    for record in make_chunk_records(count):
        records.append(
            EmbeddedChunk(
                chunk_id=record["chunk_id"],
                text=record["text"],
                embedding=[0.1] * dimension,
                metadata=record["metadata"],
            )
        )

    document_embeddings = DocumentEmbeddings(document_id="doc001", model=model, dimension=dimension, records=records)

    return document_embeddings


def chunk_ids(records):

    # Collect the chunk IDs in order
    ids = []
    for record in records:
        ids.append(record.chunk_id)

    return ids
