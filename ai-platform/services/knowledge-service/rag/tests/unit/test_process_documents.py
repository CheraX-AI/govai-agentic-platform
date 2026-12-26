"""Tests for scripts/process_documents.py with fake storage, embedder, and vector store; no service is called."""

from pathlib import Path

import pytest

from app.embeddings import embedding_service
from app.processing.pdf_extractor import DocumentSource, DocumentType
from app.processing.pipeline import process_documents
from app.vector_store.exceptions import EmbeddingMismatchError
from app.vector_store.vector_store import StoreResult
from scripts import process_documents as script
from tests.helpers import make_fake_embedder, status_error
from tests.integration.test_pipeline import PAGE_ONE_LINES, write_text_pdf

FIRST_ID = "a" * 64
SECOND_ID = "b" * 64
PREFIX = "documents/IRD/TIN_REGISTRATION/"
KEYS = [f"{PREFIX}{FIRST_ID}.pdf", f"{PREFIX}{SECOND_ID}.pdf"]

SOURCE = DocumentSource(
    department_id="IRD",
    service_id="TIN_REGISTRATION",
    document_type=DocumentType.SERVICE_GUIDELINE,
)


# Fakes

class FakeStore:
    """Lists the given keys and writes a small, distinct PDF for each download."""

    def __init__(self, keys):

        self.keys = keys
        self.downloads = []

    def check_bucket(self):
        pass

    def list_latest_documents(self, source):
        return list(self.keys)

    def download_document(self, object_key, target_dir):

        # A different line per key gives every PDF its own document_id
        self.downloads.append(object_key)
        lines = [f"Download number {len(self.downloads)}."] + PAGE_ONE_LINES
        folder = Path(target_dir) / str(len(self.downloads))
        folder.mkdir()
        pdf_path = write_text_pdf(folder / "guide.pdf", [lines])

        return pdf_path


class FakeVectorStore:
    """Says which documents are stored and records what is stored."""

    def __init__(self, stored_ids=(), mismatch=False):

        self.stored_ids = set(stored_ids)
        self.mismatch = mismatch
        self.stored = []

    def embedded_document_ids(self, document_ids):
        return self.stored_ids & set(document_ids)

    def check_embedding_model(self, model, dimension):
        if self.mismatch:
            raise EmbeddingMismatchError("Collection holds vectors from old-model (1536 dimensions)")

    def store_document(self, document_embeddings):
        self.stored.append(document_embeddings.document_id)
        return StoreResult(document_id=document_embeddings.document_id, stored_count=len(document_embeddings.records))

    def count(self):
        return len(self.stored)


# Fixtures

@pytest.fixture
def services(monkeypatch):

    # Replace every outside service the script would connect to
    store = FakeStore(KEYS)
    vector_store = FakeVectorStore()
    embedder = make_fake_embedder(batch_size=50)
    monkeypatch.setattr(script, "load_storage_settings", lambda env_file: None)
    monkeypatch.setattr(script, "create_document_store", lambda settings: store)
    monkeypatch.setattr(script, "load_settings", lambda env_file: embedder.settings)
    monkeypatch.setattr(script, "create_embedder", lambda settings: embedder)
    monkeypatch.setattr(script, "load_vector_store_settings", lambda env_file: None)
    monkeypatch.setattr(script, "create_vector_store", lambda settings, create_if_missing=True: vector_store)

    return {"store": store, "vector_store": vector_store, "embedder": embedder}


# Helper functions

def run_script(*extra):

    # Run main() for a service guideline folder
    exit_code = script.main(
        [
            "--department-id", "IRD",
            "--service-id", "TIN_REGISTRATION",
            "--document-type", "service_guideline",
            *extra,
        ]
    )

    return exit_code


# Skipping stored documents

def test_stored_documents_are_dropped():

    remaining, skipped = script.skip_stored_documents(KEYS, FakeVectorStore(stored_ids=[FIRST_ID]))

    assert remaining == [KEYS[1]]
    assert skipped == 1


def test_missing_collection_skips_nothing():

    remaining, skipped = script.skip_stored_documents(KEYS, None)

    assert remaining == KEYS
    assert skipped == 0


def test_resume_downloads_and_embeds_only_the_rest(services, capsys):

    # The first PDF was stored by an earlier run that hit the daily limit
    services["vector_store"].stored_ids = {FIRST_ID}

    exit_code = run_script("--resume")

    output = capsys.readouterr().out
    assert exit_code == script.EXIT_OK
    assert services["store"].downloads == [KEYS[1]]
    assert len(services["vector_store"].stored) == 1
    assert "Already stored, skipped: 1 PDFs" in output


def test_without_resume_every_pdf_is_processed(services):

    # Without --resume a run re-embeds everything, e.g. after a status change
    services["vector_store"].stored_ids = {FIRST_ID}

    assert run_script() == script.EXIT_OK
    assert services["store"].downloads == KEYS


def test_collection_of_another_model_fails_before_downloading(services, capsys):

    services["vector_store"].mismatch = True

    exit_code = run_script()

    assert exit_code == script.EXIT_INVALID_INPUT
    assert "Wrong collection for this model" in capsys.readouterr().err
    assert services["store"].downloads == []


# Dry run

def test_dry_run_prints_an_estimate_without_embedding(services, capsys):

    exit_code = run_script("--dry-run")

    output = capsys.readouterr().out
    assert exit_code == script.EXIT_OK
    assert "Chunks to embed:" in output
    assert "Tokens:          at most" in output
    assert "free per day" in output
    assert "ChromaDB:" not in output
    assert services["embedder"].embedding_model.document_calls == []
    assert services["vector_store"].stored == []


def test_dry_run_with_resume_estimates_only_the_rest(services, capsys):

    services["vector_store"].stored_ids = {FIRST_ID}

    exit_code = run_script("--dry-run", "--resume")

    assert exit_code == script.EXIT_OK
    assert services["store"].downloads == [KEYS[1]]
    assert services["vector_store"].stored == []


# Rate limits

def test_lasting_rate_limit_stops_embedding_and_suggests_resume(services, monkeypatch, capsys):

    # Every request is limited: nothing is stored and the summary says how to continue
    monkeypatch.setattr(embedding_service.time, "sleep", lambda seconds: None)
    services["embedder"].embedding_model.errors = [status_error(429)] * 10

    exit_code = run_script()

    output = capsys.readouterr().out
    assert exit_code == script.EXIT_FAILURES
    assert services["vector_store"].stored == []
    assert "Run again with --resume" in output


def test_pipeline_stops_calling_the_api_after_a_lasting_rate_limit(tmp_path, monkeypatch):

    # The first PDF uses up the retries; the second is chunked but never sent
    monkeypatch.setattr(embedding_service.time, "sleep", lambda seconds: None)
    embedder = make_fake_embedder(errors=[status_error(429)] * 3, max_retries=2)
    first = write_text_pdf(tmp_path / "first.pdf", [["First guide."] + PAGE_ONE_LINES])
    second = write_text_pdf(tmp_path / "second.pdf", [["Second guide."] + PAGE_ONE_LINES])

    report = process_documents([(first, SOURCE), (second, SOURCE)], embedder=embedder)

    assert report.rate_limited is True
    assert report.failed[0].error_type == "EmbeddingRateLimitError"
    assert report.processed[0].chunk_count > 0
    assert report.processed[0].embeddings is None
    assert len(embedder.embedding_model.document_calls) == 3


def test_embedding_bytes_count_the_title_and_text(tmp_path):

    # The estimate counts what would be sent: the title line plus each chunk
    pdf_path = write_text_pdf(tmp_path / "guide.pdf", [PAGE_ONE_LINES])
    titled = SOURCE.model_copy(update={"title": "Obtaining a TIN"})

    plain = process_documents([(pdf_path, SOURCE)]).processed[0]
    with_title = process_documents([(pdf_path, titled)]).processed[0]

    assert plain.embedding_bytes > 0
    assert with_title.embedding_bytes == plain.embedding_bytes + plain.chunk_count * len("Obtaining a TIN\n\n")
