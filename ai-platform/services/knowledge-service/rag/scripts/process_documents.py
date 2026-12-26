"""Extract, chunk, embed, and store in ChromaDB the PDFs stored in SeaweedFS for one department and service.

Upload the PDFs first with scripts/upload_documents.py. Then run (from the rag folder):

    python scripts/process_documents.py --department-id IRD --service-id TIN_REGISTRATION \
        --document-type service_guideline

Each PDF is downloaded to a temporary folder (deleted afterwards), extracted,
chunked, and embedded in memory, and stored in ChromaDB; no files are kept.
Only documents whose chunks were all embedded are stored, so a partly embedded
document never replaces a complete older version.

--dry-run only extracts and chunks, and prints the counts and an upper bound on the
embedding tokens and Cloudflare neurons (no embedding API call, no ChromaDB).

--resume skips the PDFs already stored in the collection, so a run stopped by the
free daily allowance continues the next day without embedding anything twice.

Exit codes: 0 everything succeeded, 1 some PDFs, chunks, or vector storage failed,
2 invalid input, settings, storage, or vector database.
"""

import argparse
import logging
import sys
import tempfile
from pathlib import Path

# Running "python scripts/process_documents.py" puts only scripts/ on the path, so add rag/
RAG_ROOT = Path(__file__).resolve().parent.parent
if str(RAG_ROOT) not in sys.path:
    sys.path.insert(0, str(RAG_ROOT))

from pydantic import ValidationError

from app.embeddings.embedding_service import (
    EmbeddingConfigError,
    InvalidEmbeddingError,
    create_embedder,
    format_validation_error,
    load_settings,
)
from app.processing.pdf_extractor import DocumentSource, DocumentType, PublicationStatus
from app.processing.pipeline import FailedDocument, process_documents
from app.storage.config import load_storage_settings
from app.storage.exceptions import StorageError
from app.storage.object_storage import create_document_store, document_id_from_key
from app.vector_store.config import load_vector_store_settings
from app.vector_store.exceptions import (
    CollectionNotFoundError,
    EmbeddingMismatchError,
    VectorStoreError,
)
from app.vector_store.vector_store import create_vector_store

EXIT_OK = 0
EXIT_FAILURES = 1
EXIT_INVALID_INPUT = 2

DEFAULT_ENV_FILE = RAG_ROOT / ".env"

# Cloudflare price list for @cf/qwen/qwen3-embedding-0.6b, used only for the dry-run estimate
NEURONS_PER_MILLION_TOKENS = 1075
FREE_NEURONS_PER_DAY = 10_000


# Public functions

def main(argv=None):

    # Read the command-line options
    args = parse_arguments(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")

    # Check the ownership metadata applied to every PDF in this run
    try:
        source = DocumentSource(
            department_id=args.department_id,
            service_id=args.service_id,
            document_type=args.document_type,
            title=args.title,
            publication_status=args.status,
        )
    except ValidationError as error:
        print(f"Invalid document source: {format_validation_error(error)}", file=sys.stderr)
        return EXIT_INVALID_INPUT

    try:
        # Connect to SeaweedFS and check the bucket before any work
        store = create_document_store(load_storage_settings(env_file=args.env_file))
        store.check_bucket()

        # Find the newest stored version of each PDF for this department and service
        object_keys = store.list_latest_documents(source)

    except StorageError as error:
        print(f"Object storage unavailable: {error}", file=sys.stderr)
        return EXIT_INVALID_INPUT

    if not object_keys:
        print("No stored PDF files found for this department and service")
        return EXIT_OK

    # Check the embedding settings before downloading, so a missing key fails fast
    try:
        embedder = load_embedder(args)
    except EmbeddingConfigError as error:
        print(f"Invalid embedding settings: {error}", file=sys.stderr)
        return EXIT_INVALID_INPUT

    # Connect to ChromaDB before downloading, so a stopped database or another model fails fast
    try:
        vector_store = load_vector_store(args, embedder)
    except EmbeddingMismatchError as error:
        print(f"Wrong collection for this model: {error}", file=sys.stderr)
        return EXIT_INVALID_INPUT
    except VectorStoreError as error:
        print(f"Vector database unavailable: {error}", file=sys.stderr)
        return EXIT_INVALID_INPUT

    # Skip the PDFs a stopped run already stored, so no request is spent twice
    skipped_count = 0
    if args.resume:
        try:
            object_keys, skipped_count = skip_stored_documents(object_keys, vector_store)
        except VectorStoreError as error:
            print(f"Vector database unavailable: {error}", file=sys.stderr)
            return EXIT_INVALID_INPUT
        print(f"Already stored, skipped: {skipped_count} PDFs")

    # The temporary folder is deleted afterwards, so no government PDFs stay on disk
    download_failures = []
    with tempfile.TemporaryDirectory() as download_dir:
        items = []
        for object_key in object_keys:

            # Download the PDF; one failed download should not stop the batch
            try:
                pdf_path = store.download_document(object_key, download_dir)
            except StorageError as error:
                download_failures.append(
                    FailedDocument(source_file=object_key, error_type=type(error).__name__, message=str(error))
                )
                continue

            # Record where the original is stored, so every chunk points back to it
            document_source = source.model_copy(update={"object_key": object_key})
            items.append((pdf_path, document_source))

        # Run extraction, chunking, and embedding
        report = process_documents(items, embedder=embedder)

    report.failed.extend(download_failures)

    # Store the fully embedded documents in ChromaDB; a dry run stores nothing
    store_results = []
    if embedder is None:
        vector_store = None
    if vector_store is not None:
        store_results = store_documents(report, vector_store)

    # Print a summary, then report failures through the exit code
    print_summary(report, embedder, vector_store, store_results)
    if embedder is None:
        print_estimate(report)
    if report.failed or report.failed_chunk_count:
        return EXIT_FAILURES

    return EXIT_OK


# Helper functions

def parse_arguments(argv):

    parser = argparse.ArgumentParser(description="Extract, chunk, and embed the PDFs stored in SeaweedFS.")
    parser.add_argument("--department-id", required=True, help="Department that owns the documents")
    parser.add_argument("--service-id", default=None, help="Service ID, required for service guidelines")
    parser.add_argument("--title", default=None, help="Document title, added to every chunk's embedding for context")
    parser.add_argument(
        "--document-type",
        required=True,
        choices=[document_type.value for document_type in DocumentType],
    )
    parser.add_argument(
        "--status",
        default=PublicationStatus.PUBLISHED.value,
        choices=[status.value for status in PublicationStatus],
        help="Only published documents can be found by search; drafts are stored but hidden",
    )
    parser.add_argument("--env-file", default=DEFAULT_ENV_FILE, help="File with the embedding, storage, and ChromaDB settings")
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Only extract and chunk, and estimate the embedding cost; no embedding API, no ChromaDB",
    )
    parser.add_argument(
        "--resume",
        action="store_true",
        help="Skip PDFs already stored in the collection, e.g. to continue after the daily limit",
    )

    return parser.parse_args(argv)


def load_embedder(args):
    """Create the embedder, or return None for a dry run."""

    if args.dry_run:
        return None

    # Raises EmbeddingConfigError when the settings are missing or invalid
    embedder = create_embedder(load_settings(env_file=args.env_file))

    return embedder


def load_vector_store(args, embedder):
    """Connect to ChromaDB, or return None when nothing will be stored or skipped."""

    # A dry run needs ChromaDB only to skip stored PDFs
    if embedder is None and not args.resume:
        return None

    settings = load_vector_store_settings(env_file=args.env_file)

    # A dry run never creates the collection; a missing one has nothing to skip
    if embedder is None:
        try:
            vector_store = create_vector_store(settings, create_if_missing=False)
        except CollectionNotFoundError:
            return None
        return vector_store

    # Raises a VectorStoreError when the settings are invalid or ChromaDB is not reachable
    vector_store = create_vector_store(settings)

    # Vectors of another model or size cannot share the collection
    vector_store.check_embedding_model(embedder.settings.model, embedder.settings.dimensions)

    return vector_store


def skip_stored_documents(object_keys, vector_store):
    """Drop the PDFs whose chunks are already in the collection; return the rest and the skipped count."""

    # Without a collection nothing is stored yet
    if vector_store is None:
        return object_keys, 0

    # The storage key names the document_id, which is also the stored chunks' document_id
    document_ids = set()
    for object_key in object_keys:
        document_ids.add(document_id_from_key(object_key))
    stored_ids = vector_store.embedded_document_ids(document_ids)

    # Only complete documents are stored, so a stored document needs no more embedding
    remaining_keys = []
    for object_key in object_keys:
        if document_id_from_key(object_key) not in stored_ids:
            remaining_keys.append(object_key)

    skipped_count = len(object_keys) - len(remaining_keys)

    return remaining_keys, skipped_count


def store_documents(report, vector_store):
    """Store each fully embedded document in ChromaDB. Failures are added to the report."""

    store_results = []
    for document in report.processed:

        # Nothing was embedded, e.g. a scanned PDF or a rejected key
        if document.embeddings is None:
            continue

        # A partly embedded document must not replace a complete older version
        if document.failed_chunk_ids:
            continue

        try:
            # Store the document's embeddings
            store_results.append(vector_store.store_document(document.embeddings))

        except (InvalidEmbeddingError, VectorStoreError) as error:
            report.failed.append(
                FailedDocument(
                    source_file=document.source_file,
                    error_type=type(error).__name__,
                    message=str(error),
                )
            )

    return store_results


def print_summary(report, embedder, vector_store=None, store_results=()):

    # Totals for the run
    print()
    print(f"Processed PDFs:  {len(report.processed)}")
    print(f"Failed PDFs:     {len(report.failed)}")

    if embedder is not None:
        embedded = 0
        for document in report.processed:
            embedded += document.embedded_chunk_count
        print(f"Model:           {embedder.settings.model} ({embedder.settings.dimensions} dimensions)")
        print(f"Chunks embedded: {embedded}")
        print(f"Chunks failed:   {report.failed_chunk_count}")

    if vector_store is not None:
        stored_chunks = 0
        old_versions = 0
        for result in store_results:
            stored_chunks += result.stored_count
            old_versions += len(result.removed_old_versions)
        print(f"ChromaDB:        {len(store_results)} documents, {stored_chunks} chunks stored")
        print(f"Old versions:    {old_versions} removed")

        # The count is only informative, so a lost connection here does not fail the run
        try:
            print(f"Collection size: {vector_store.count()} chunks")
        except VectorStoreError:
            print("Collection size: unknown (ChromaDB not reachable)")

    # Details of each failure
    for failure in report.failed:
        print(f"  FAILED {failure.source_file}: {failure.error_type} - {failure.message}")

    for document in report.processed:
        if document.needs_ocr:
            print(f"  NEEDS OCR {document.source_file}: no extractable text")
        if document.failed_chunk_ids:
            print(f"  PARTIAL {document.source_file}: {len(document.failed_chunk_ids)} chunks not embedded")
            if vector_store is not None:
                print(f"  NOT STORED {document.source_file}: run again to embed the rest, then it is stored")

    if report.embedding_stopped:
        print("  Embedding stopped: the embedding API rejected the API key. Fix it and run again.")

    if report.rate_limited:
        print("  Embedding stopped: rate limited (e.g. the free daily allowance is used up).")
        print("  Run again with --resume after 00:00 UTC; stored PDFs are skipped.")


def print_estimate(report):

    # Byte-level tokenizers never produce more tokens than UTF-8 bytes, so this is an upper bound
    chunk_count = 0
    total_bytes = 0
    for document in report.processed:
        chunk_count += document.chunk_count
        total_bytes += document.embedding_bytes
    neurons = total_bytes * NEURONS_PER_MILLION_TOKENS / 1_000_000

    print(f"Chunks to embed: {chunk_count}")
    print(f"Tokens:          at most {total_bytes} (English text is about a quarter of this)")
    print(f"Neurons:         at most {neurons:.0f} of {FREE_NEURONS_PER_DAY} free per day")


if __name__ == "__main__":
    sys.exit(main())
