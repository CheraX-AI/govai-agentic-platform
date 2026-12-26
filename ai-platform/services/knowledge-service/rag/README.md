# Knowledge Service RAG

LangChain-based document processing and retrieval for the GovAI knowledge service.
It reads PDFs from SeaweedFS, extracts their text, splits it into chunks, embeds them
with Cloudflare Workers AI (`@cf/qwen/qwen3-embedding-0.6b`, 1024 dimensions), and stores them in ChromaDB, all in memory: no document text is written to
disk. The agent searches them through the internal retrieval API.

For the everyday commands (start, process documents, search, test), see
[ai-platform/README.md](../../../README.md).

## Folder structure

```text
rag/
├── app/
│   ├── api/
│   │   └── main.py               # Internal retrieval API for agent-service (POST /api/v1/retrieve)
│   ├── processing/
│   │   ├── pdf_extractor.py      # Extracts text from PDF pages
│   │   ├── chunker.py            # Splits extracted text into chunks
│   │   └── pipeline.py           # Runs extraction, chunking, and embedding in order
│   ├── embeddings/
│   │   ├── config.py             # Embedding settings read from .env
│   │   ├── exceptions.py         # Errors and embedding API error classification
│   │   ├── models.py             # Pydantic models
│   │   ├── validators.py         # Chunk, metadata, and vector checks
│   │   ├── storage.py            # Vector-store input (to_vector_store_batch)
│   │   └── embedding_service.py  # Embedding client, batching, retries, embed_document()
│   ├── storage/
│   │   ├── config.py             # SeaweedFS settings read from .env
│   │   ├── exceptions.py         # Storage errors
│   │   └── object_storage.py     # DocumentStore: upload, download, list PDFs (S3 API)
│   └── vector_store/
│       ├── config.py             # ChromaDB settings read from .env
│       ├── exceptions.py         # Vector database errors
│       └── vector_store.py       # VectorStore: store, read, delete, search chunks in ChromaDB
├── dashboard.py                  # Development dashboard: SeaweedFS folders, PDF upload, live embedding steps
├── scripts/
│   ├── upload_documents.py       # Uploads PDF files to SeaweedFS
│   ├── process_documents.py      # SeaweedFS PDFs → chunks → embeddings → ChromaDB
│   └── search_documents.py       # Searches the stored chunks with a question
├── tests/
│   ├── unit/                     # Unit tests, offline (fake embedding client)
│   ├── integration/              # Real SeaweedFS, ChromaDB, and embedding API; the scripts end to end
├── .env.example                  # Template for .env (embedding, SeaweedFS, ChromaDB settings, empty secrets)
├── Dockerfile                    # Image for the internal retrieval API (and the scripts)
├── .dockerignore                 # Keeps .env, .venv, tests, and caches out of the image
├── pytest.ini
└── requirements.txt
```

## Dependencies

| Package | Purpose |
| --- | --- |
| `langchain-community` | `PyPDFLoader` for reading PDF pages |
| `pypdf` | PDF parser used by `PyPDFLoader` |
| `langchain-text-splitters` | `RecursiveCharacterTextSplitter` for chunking |
| `langchain-core` | Shared LangChain `Document` type |
| `langchain-openai` | `OpenAIEmbeddings` on Cloudflare's OpenAI-compatible `/ai/v1` endpoint |
| `pydantic` | Settings, chunk, and result models |
| `numpy` | Vector checks (NaN and infinity) and similarity maths |
| `boto3`, `botocore` | S3 client for the SeaweedFS object storage |
| `chromadb-client` | HTTP client for the ChromaDB vector database |
| `fastapi`, `uvicorn` | Internal retrieval API for agent-service |
| `python-dotenv` | Loads embedding, storage, and ChromaDB settings from `.env` |
| `pytest` | Running tests |

## Installation

### Prerequisites

- Python 3.10 or newer

Check your version:

```powershell
python --version
```

If `python` points to an older version, use the full path to your Python 3
installation in the commands below.

### 1. Go to the RAG folder

From the repository root:

```powershell
cd ai-platform/services/knowledge-service/rag
```

### 2. Create a virtual environment

```powershell
python -m venv .venv
```

The `.venv` folder is ignored by Git.

### 3. Activate the virtual environment

```powershell
.venv\Scripts\Activate.ps1
```

On macOS or Linux, use `source .venv/bin/activate`.

If PowerShell blocks the script, allow scripts for the current session and try again:

```powershell
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
```

### 4. Install the dependencies

```powershell
pip install -r requirements.txt
```

This also installs the shared masking package (`ai-platform/shared`, imported as
`govai_privacy`), the same way the Docker image does. Run it from this folder, because the
path in `requirements.txt` is relative.

### 5. Verify the installation

```powershell
python -c "from langchain_community.document_loaders import PyPDFLoader; from langchain_text_splitters import RecursiveCharacterTextSplitter; print('ok')"
```

The command prints `ok` when the dependencies are installed correctly.

### Deactivate

```powershell
deactivate
```

## Documents

The original PDFs are stored in SeaweedFS (see [Document storage](#document-storage-seaweedfs)),
and processing reads them only from there. Processing keeps everything in memory and
stores the result in ChromaDB, so no extracted text, chunks, or vectors are saved to disk.
Do not commit government documents to Git.

## Embedding settings

All embedding settings, including the Cloudflare API token and every model detail, live in
`rag/.env`. The code has no default values, so each variable below is required.

### Set up `.env`

1. Copy the template:

   ```powershell
   Copy-Item .env.example .env
   ```

2. In the Cloudflare dashboard, copy your account ID and create an API token with the
   Workers AI permission. Open `.env` and set the endpoint with your account ID, the token,
   the model, and its dimensions. Keep the other values or change them.

| Variable | Example | Purpose |
| --- | --- | --- |
| `EMBEDDING_ENDPOINT` | `https://api.cloudflare.com/client/v4/accounts/<account_id>/ai/v1` | OpenAI-compatible API; must be `https://` and end with `/v1` |
| `EMBEDDING_API_KEY` | | Secret Cloudflare API token (Workers AI permission) |
| `EMBEDDING_MODEL` | `@cf/qwen/qwen3-embedding-0.6b` | The embedding model |
| `EMBEDDING_DIMENSIONS` | `1024` | Vector size of the model; every returned vector is checked against it |
| `EMBEDDING_BATCH_SIZE` | `50` | Chunks per API request, 1–50 |
| `EMBEDDING_MAX_RETRIES` | `2` | Retries for timeouts (408), rate limits (429), server errors (5xx), and dropped connections, 0–5 |
| `EMBEDDING_RETRY_DELAY_SECONDS` | `1.0` | Wait before the first retry; doubles on each further retry. A `Retry-After` header in seconds is used instead; no wait is longer than 60 seconds |

A 401 or 403 stops embedding at once. A 429 that lasts through every retry (for example,
the free daily allowance is used up) also stops embedding, so no more requests are spent;
continue later with `--resume` (see [Processing documents](#processing-documents)).

### How the settings are loaded

- `load_settings()` reads `rag/.env` directly; nothing else needs to load it.
- Real environment variables override values in `.env`, which is useful in CI.
- The script can use another file with `--env-file`.
- A missing or blank value stops the run before any PDF is processed, with a message
  that names the variable, for example `EMBEDDING_API_KEY is required in .env`.

### Keeping the key secret

- `.env` is ignored by Git. Never commit it, and never put the key in code, logs, or chat.
- The key is held as a Pydantic `SecretStr`, so it is hidden when settings are printed,
  and error messages never include it.
- Only `.env.example`, with an empty key, is committed.

Every chunk is sent to Cloudflare Workers AI. Use it only with documents that are approved
for that. Personal details (NIC, passport, phone, email, and the other `govai_privacy`
patterns) are masked in every question and chunk, title included, before anything is sent.
Text is not split by the client, and Cloudflare cuts an over-long input instead of
rejecting it, so the chunker's 1,000-character chunks are what keep every chunk whole. Questions are sent with Qwen3's retrieval instruction in front; chunks are
sent plain.

Changing the model or its dimensions means every document must be embedded again into a
new collection. Every stored chunk records its model, and storing or searching refuses a
collection that holds another model's vectors or another vector size, so vectors are never
mixed.

### Free daily allowance

The Workers Free plan includes 10,000 neurons a day (reset at 00:00 UTC); requests beyond
it fail. `qwen3-embedding-0.6b` costs 1,075 neurons per million input tokens, about
9 million tokens a day, shared by processing and live questions. Before a large run,
check the cost with `--dry-run`, and use `--resume` to continue a stopped run.

## Document storage (SeaweedFS)

The original PDFs are kept in SeaweedFS, an S3-compatible object store that runs in
Docker. `process_documents.py` reads PDFs only from SeaweedFS, so every document must
be uploaded first.

```text
PDF on your computer ──upload_documents.py──► SeaweedFS ──process_documents.py──► ChromaDB
```

### Start SeaweedFS

Follow [infrastructure/object-storage/README.md](../../../../infrastructure/object-storage/README.md):
create the root `.env`, run `docker compose up -d seaweedfs`, and create the
`govai-knowledge` bucket once.

### Storage settings

Add these to `rag/.env`, with the same values as the `OBJECT_STORAGE_*` entries in the
repository root `.env` (docker-compose creates the SeaweedFS user from those):

| Variable | Example | Purpose |
| --- | --- | --- |
| `OBJECT_STORAGE_ENDPOINT` | `http://localhost:8333` | S3 API address; inside Docker use `http://seaweedfs:8333` |
| `OBJECT_STORAGE_BUCKET` | `govai-knowledge` | Bucket for verified government documents |
| `OBJECT_STORAGE_REGION` | `ap-south-1` | Any region name; only used for request signing |
| `OBJECT_STORAGE_ACCESS_KEY` | `govai_access_key` | Secret; same as the root `.env` |
| `OBJECT_STORAGE_SECRET_KEY` | | Secret; same as the root `.env` |

Both keys are held as `SecretStr` and never appear in logs or error messages.

### Upload documents

Every PDF must be uploaded with `scripts/upload_documents.py` before it can be processed.
The PDF can be in any folder on your computer.

#### Step 1: Check that SeaweedFS is running

From the repository root:

```powershell
docker compose ps seaweedfs
```

The `STATUS` column must show `Up`. If it does not, run `docker compose up -d seaweedfs`.

#### Step 2: Go to the RAG folder and activate the virtual environment

```powershell
cd ai-platform/services/knowledge-service/rag
.venv\Scripts\Activate.ps1
```

#### Step 3: Upload the PDF

Give the full path of the PDF with `--file`. Put the path in quotes if it has spaces.

```powershell
python scripts/upload_documents.py --department-id IRD --service-id TIN_REGISTRATION --document-type service_guideline --file "C:\Users\me\Downloads\TIN_guide.pdf"
```

| Option | Purpose |
| --- | --- |
| `--department-id` | Department that owns the PDF, e.g. `IRD` (required) |
| `--service-id` | Service the PDF belongs to, e.g. `TIN_REGISTRATION` (required for `service_guideline`) |
| `--document-type` | `service_guideline` or `department_guideline` (required) |
| `--file` | One or more PDF paths, separated by spaces (required) |
| `--env-file` | Settings file, default `rag/.env` |

IDs may contain only letters, digits, `_` and `-`, because they become folder names in
the bucket.

To upload several PDFs for the same service at once, list them all after `--file`:

```powershell
python scripts/upload_documents.py --department-id IRD --service-id TIN_REGISTRATION --document-type service_guideline --file "C:\docs\TIN_guide.pdf" "C:\docs\TIN_faq.pdf"
```

For a department guideline, leave out `--service-id`:

```powershell
python scripts/upload_documents.py --department-id IRD --document-type department_guideline --file "C:\docs\IRD_overview.pdf"
```

#### Step 4: Read the result

The script prints one line for each file:

```text
  UPLOADED TIN_guide.pdf -> documents/IRD/TIN_REGISTRATION/619b6495...0085c.pdf
  SKIPPED  TIN_faq.pdf (already stored as documents/IRD/TIN_REGISTRATION/3f2a...91d.pdf)
  FAILED   notes.pdf: File is not a PDF: notes.pdf

PDFs: 3, failed: 1
```

| Result | Meaning |
| --- | --- |
| `UPLOADED` | The PDF is now stored in SeaweedFS |
| `SKIPPED` | The same PDF was already stored, so nothing changed |
| `FAILED` | The file was not uploaded; the reason is shown after it |

Exit codes: `0` success, `1` some files failed, `2` invalid options, settings, or
storage (for example SeaweedFS not running).

#### Step 5: Check the file in the browser (optional)

Open http://localhost:8888/buckets/govai-knowledge/documents/ and go to the department
and service folder. The PDF is listed under its `document_id`.

Use the Filer page only to look at files, not to upload them. A PDF uploaded there gets
no `document_id` name or metadata, so processing reports it as failed.

#### Step 6: Process the uploaded PDFs

See [Processing documents](#processing-documents).

#### Upload problems

| Message | Fix |
| --- | --- |
| `Object storage unavailable: Object storage is not reachable` | Start SeaweedFS (step 1) |
| `Object storage unavailable: Bucket not found: govai-knowledge` | Create the bucket, see [infrastructure/object-storage/README.md](../../../../infrastructure/object-storage/README.md) |
| `Object storage unavailable: ... rejected the access key or secret key` | Make the `OBJECT_STORAGE_*` keys in `rag/.env` match the root `.env` |
| `OBJECT_STORAGE_... is required in .env` | Add the storage settings to `rag/.env` (see [Storage settings](#storage-settings)) |
| `FAILED ... PDF file not found` | Check the path after `--file` |
| `FAILED ... File is not a PDF` or `exceeds ... bytes` | Only real PDFs up to 50 MB can be uploaded |

#### How the PDFs are stored

Each PDF is stored under a key built from its content (its SHA-256 `document_id`):

```text
documents/<department_id>/<service_id>/<document_id>.pdf     # service guideline
documents/<department_id>/_department/<document_id>.pdf      # department guideline
```

- The same PDF always gets the same key, so running the upload again prints `SKIPPED`
  and never creates a duplicate.
- A revised PDF has different content, so it is stored under a new key; the old version
  is kept.
- Files that are not real PDFs, or are larger than 50 MB, are not uploaded.
- Object metadata holds only the IDs and the URL-encoded file name (S3 metadata must be
  ASCII, so Sinhala and Tamil names are encoded).

### Use in code

```python
from app.storage.config import load_storage_settings
from app.storage.object_storage import create_document_store

store = create_document_store(load_storage_settings())
store.check_bucket()
stored = store.upload_document("C:/Users/me/Downloads/guide.pdf", source)
pdf_path = store.download_document(stored.object_key, "downloads")
```

`DocumentStore` is the only code that uses boto3, so the object store can be replaced by
changing `app/storage/object_storage.py` alone.

| Error | Meaning |
| --- | --- |
| `StorageConfigError` | A storage setting is missing or invalid |
| `StorageConnectionError` | SeaweedFS is not running or not reachable |
| `StorageAuthError` | SeaweedFS rejected the access key or secret key |
| `BucketNotFoundError` | The bucket has not been created |
| `DocumentNotFoundError` | No document is stored under the key |

## Vector database (ChromaDB)

The chunk embeddings are stored in ChromaDB, in the `govai_knowledge` collection. It is
created automatically the first time a document is stored, with cosine distance.

### Start ChromaDB

From the repository root:

```powershell
docker compose up -d chromadb chromadb-dashboard
```

See [infrastructure/chromadb/README.md](../../../../infrastructure/chromadb/README.md).
The dashboard at http://localhost:8501 shows the collections and records.

### ChromaDB settings

Add these to `rag/.env`:

| Variable | Example | Purpose |
| --- | --- | --- |
| `CHROMA_HOST` | `localhost` | ChromaDB host; inside Docker use `chromadb` |
| `CHROMA_PORT` | `8001` | The `CHROMA_PORT` from the root `.env`; inside Docker use `8000` |
| `CHROMA_COLLECTION` | `govai_knowledge_qwen3_1024` | Collection for all document chunks; one collection per embedding model |

### What is stored

One record per chunk:

| Field | Content |
| --- | --- |
| ID | `chunk_id`, `<document_id>:<chunk_index>`, stable for the same PDF content |
| Embedding | The 1024-number vector from the embedding model |
| Document | The chunk text |
| Metadata | `document_id`, `department_id`, `service_id`, `document_type`, `document_title`, `source_file`, `page_number`, `chunk_index`, `object_key` (the PDF in SeaweedFS), `embedding_model` |

### Storage rules

- **No duplicates:** records are upserted by `chunk_id`, so processing again updates
  them instead of adding copies.
- **Stale chunks removed:** if a document now has fewer chunks (for example after a
  chunk-size change), its extra old chunks are deleted.
- **Old versions replaced:** a revised PDF with the same department, service (or
  department guideline), and file name replaces the older version's chunks. The new
  chunks are written first, so the document is never missing. Both PDFs stay in
  SeaweedFS; processing only uses the newest upload of each file.
- **Complete documents only:** a document is stored only when all its chunks were
  embedded, so a partly embedded version never replaces a complete one.
- **One model per collection:** vectors from another model, or of another size, are
  rejected with `EmbeddingMismatchError`. After changing `EMBEDDING_MODEL`, use a new
  collection name or delete the collection and process every document again.

### Use in code

```python
from app.vector_store.config import load_vector_store_settings
from app.vector_store.vector_store import create_vector_store, metadata_filter

vector_store = create_vector_store(load_vector_store_settings())
vector_store.store_document(embedding_file)          # from app.embeddings.load_embeddings
chunks = vector_store.get_document_chunks(document_id)
chunk = vector_store.get_chunk(chunk_id)
results = vector_store.search(query_vector, top_k=5, where=metadata_filter(department_id="IRD"))
vector_store.delete_document(document_id)
```

`VectorStore` is the only code that uses chromadb, so the vector database can be
replaced by changing `app/vector_store/vector_store.py` alone.

| Error | Meaning |
| --- | --- |
| `VectorStoreConfigError` | A ChromaDB setting is missing or invalid |
| `VectorStoreConnectionError` | ChromaDB is not running or not reachable |
| `EmbeddingMismatchError` | Vectors from another model or size than the collection holds |
| `ChunkNotFoundError` | No record has the requested chunk ID |

## Processing documents

Upload the PDFs first (see [Upload documents](#upload-documents)) and start ChromaDB
(see [Start ChromaDB](#start-chromadb)), then run from the `rag` folder:

```powershell
python scripts/process_documents.py --department-id IRD --service-id TIN_REGISTRATION --document-type service_guideline
```

For each PDF stored for that department and service (newest version of each file), the
script:

1. downloads it to a temporary folder (deleted afterwards) and checks it against the
   SHA-256 in its key;
2. extracts the text of every page;
3. splits the text into chunks, each with an `object_key` pointing to the PDF in SeaweedFS;
4. embeds the chunks with Cloudflare Workers AI;
5. stores the fully embedded documents in ChromaDB.

All steps run in memory; nothing but the temporary PDF is written to disk.

It checks SeaweedFS, the embedding settings, and ChromaDB before downloading anything, so a
missing setting, a stopped container, or a collection that holds another model's vectors
fails fast.

| Option | Purpose |
| --- | --- |
| `--department-id` | Department that owns the documents (required) |
| `--service-id` | Service the documents belong to (required for `service_guideline`) |
| `--title` | Document title, e.g. `"Obtaining a Taxpayer Identification Number (TIN)"`. Each chunk is embedded with the title in front, so chunks that never repeat the topic are still found; the stored text is unchanged. |
| `--document-type` | `service_guideline` or `department_guideline` (required) |
| `--status` | `published` (default) or `draft`; only published documents can be found |
| `--env-file` | Settings file, default `rag/.env` |
| `--dry-run` | Only extract and chunk, and print the chunk count with an upper bound on tokens and neurons (no embedding API, no ChromaDB unless `--resume`) |
| `--resume` | Skip PDFs already stored in the collection, e.g. to continue after the daily limit |

The summary ends with the ChromaDB result:

```text
Processed PDFs:  1
Failed PDFs:     0
Model:           @cf/qwen/qwen3-embedding-0.6b (1024 dimensions)
Chunks embedded: 9
Chunks failed:   0
ChromaDB:        1 documents, 9 chunks stored
Old versions:    0 removed
Collection size: 9 chunks
```

Exit codes: `0` success, `1` some PDFs, chunks, or ChromaDB storage failed, `2` invalid
options, settings, SeaweedFS, or ChromaDB.

A document is stored only when every chunk was embedded. A failed batch is reported,
and that document is not stored, so a partly embedded version never replaces a complete
one; run the script again to embed and store it. Without `--resume` every run embeds all
chunks again (needed after a `--status` change); ChromaDB updates the records by
`chunk_id`, so nothing is duplicated. If the API key is rejected or the rate limit lasts,
embedding stops, but the remaining PDFs are still extracted and chunked.

### Re-embedding into a new collection

To move to another model, embed everything into a new collection and switch to it only
when it is complete. Set `CHROMA_COLLECTION` (for example `govai_knowledge_qwen3_1024`) in
the settings file, then for each department and service:

```powershell
# Cost estimate first: no embedding call, no writes
python scripts/process_documents.py --department-id IRD --service-id TIN_REGISTRATION --document-type service_guideline --dry-run --resume

# Embed; if the daily allowance runs out, run the same command again after 00:00 UTC
python scripts/process_documents.py --department-id IRD --service-id TIN_REGISTRATION --document-type service_guideline --resume
```

`--resume` skips every PDF whose chunks are already in the collection. Only complete
documents are stored, so a stopped run never leaves a half-embedded document behind.

## Dashboard (development)

`dashboard.py` is a small Streamlit page for uploading PDFs without the scripts. It shows the
SeaweedFS folders (`documents/<department>/<service>/`), uploads a PDF into a folder, then
extracts, embeds, and stores it in ChromaDB one step at a time. The icon on the right of each
PDF opens the steps with their times; a failed PDF has a Retry button, and Delete removes the
PDF and its embeddings. It has no login, so it is for development only.

```powershell
# From the repository root, with the root and ai-platform compose files (see ai-platform/README.md)
docker compose up -d --build knowledge-dashboard
```

Open http://127.0.0.1:8503. Without Docker, run `streamlit run dashboard.py` from this folder.

Folders are only key prefixes, so a new empty folder is a zero-byte `.keep` object (hidden from
the PDF lists). The upload by file name reads `Department_Service.pdf`, for example
`IRD_TIN_REGISTRATION.pdf`; a name without `_` is a department guideline. Uploading the same
file name again replaces the old version.

## Searching documents

To check what the stored chunks return for a question, run from the `rag` folder:

```powershell
python scripts/search_documents.py "How do I register for a TIN?" --department-id IRD --service-id TIN_REGISTRATION --top-k 3
```

The question is embedded with the same embedding model, and the closest chunks are printed
with their distance (smaller is closer, 0 to 2), file, page, chunk ID, and SeaweedFS key.

| Option | Purpose |
| --- | --- |
| `question` | The question (required) |
| `--top-k` | Number of results, 1–50, default 5 |
| `--department-id`, `--service-id` | Only search these documents |
| `--env-file` | Settings file, default `rag/.env` |

## Retrieval API (internal)

agent-service reaches the RAG through this API. Citizens and the frontend never call
it; they talk to the agent, and the agent calls this API when it answers a question.

```text
Client ──► agent-service (Knowledge Agent) ──► POST /api/v1/retrieve ──► Retriever ──► Cloudflare Workers AI + ChromaDB
```

### Start it

Start ChromaDB first (see [Start ChromaDB](#start-chromadb)), then from the `rag` folder:

```powershell
uvicorn app.api.main:app --host 127.0.0.1 --port 8020
```

- Always use `--host 127.0.0.1`: the API is only for agent-service on the same machine.
  It has no CORS settings, so a browser cannot call it.
- The `Retriever` is created at startup from `rag/.env`, so a missing setting or a stopped
  ChromaDB stops the startup with a clear message.
- Use the port that `KNOWLEDGE_SERVICE_URL` in `agent-service/.env` points to (8020 in
  the examples; ChromaDB already uses 8001).

Check it: `curl http://127.0.0.1:8020/health` returns `{"status":"ok"}`.

### Run it in Docker

The `Dockerfile` in this folder builds the `govai-knowledge-service` image, and
`ai-platform/docker-compose.ai.yml` runs it as the `knowledge-service` service together
with the agent. All commands are in [ai-platform/README.md](../../../README.md).

- Settings come from `rag/.env` at runtime (never copied into the image); compose sets
  `CHROMA_HOST=chromadb`, `CHROMA_PORT=8000`, and `OBJECT_STORAGE_ENDPOINT=http://seaweedfs:8333`.
- The port is not published: in Docker, only the agent container can call the API.
- The scripts run in the same image, e.g. after setting `COMPOSE_FILE` (see ai-platform/README.md):

  ```powershell
  docker compose run --rm knowledge-service python scripts/search_documents.py "How do I register for a TIN?" --top-k 3
  ```

### Endpoints

| Method and path | Purpose |
| --- | --- |
| `GET /health` | `{"status": "ok"}` when the API is running |
| `POST /api/v1/retrieve` | The chunks of published documents that best match a question |

Request (only `question` is required; the others default to the `Retriever` defaults):

```json
{ "question": "How do I register for a TIN?", "top_k": 5, "department_id": null, "service_id": null, "max_distance": null }
```

The response is the `RetrievalResponse` described in [Searching documents](#searching-documents):
the cleaned question, the options used, and `results` with each chunk's text, title,
file, page, IDs, distance, and similarity, best first. No match is an empty `results` list.

An `X-Request-ID` header from agent-service is logged with the request, so one question
can be followed through both services. The question itself is never logged.

| Error | Status | `detail` example |
| --- | --- | --- |
| `InvalidQueryError` | 422 | `question: Value error, question is empty` |
| `QueryEmbeddingError` | 503 | `The embedding API rejected the API key` |
| `RetrievalUnavailableError` | 503 | `ChromaDB is not reachable` |
| `RetrievalConfigError` and others | 500 | `Documents were embedded with ..., but queries use ...` |

Every error body is `{"detail": "<short message>"}`, without the question or a stack trace.

## Tests

```powershell
pytest
```

The unit tests run offline and never call the embedding API: they use a fake embedding
client that raises real `openai` errors (401, 400, 429 with or without `Retry-After`, 5xx,
dropped connections), so batching, retries, rate limits, and the rejected-key handling are
covered without spending the free allowance.

The integration tests that embed (`test_pipeline.py`, `test_embedding_quality.py`, and
the script tests) call the **real Cloudflare Workers AI API** with the settings in `rag/.env`
and are skipped without them. They send only short synthetic sentences, never real
government documents, and use the free daily allowance, so run them only on purpose.

The integration tests use the **real SeaweedFS and ChromaDB containers** with the
settings in `rag/.env`, but never the real data: they use a separate
`govai-knowledge-test` bucket and a `govai_knowledge_test` collection, created and
deleted by the tests (see `tests/integration/conftest.py`). Without the settings or a
running container they are skipped, and `pytest -rs` shows why.

| Test file | Needs |
| --- | --- |
| `tests/unit/*` | Nothing (fake embedding client; `test_api.py` uses a fake Retriever) |
| `tests/integration/test_seaweedfs.py` | SeaweedFS |
| `tests/integration/test_chromadb.py` | ChromaDB (synthetic vectors, no embedding API) |
| `tests/integration/test_embedding_quality.py` | Embedding API |
| `tests/integration/test_process_documents_script.py` | SeaweedFS, ChromaDB, embedding API |
| `tests/integration/test_search_script.py` | SeaweedFS, ChromaDB, embedding API |

| What | Command |
| --- | --- |
| All tests | `pytest` |
| Unit tests only | `pytest tests/unit` |
| Embedding unit tests | `pytest tests/unit -k embedding` |
| SeaweedFS tests | `pytest tests/integration/test_seaweedfs.py tests/unit/test_object_storage.py tests/unit/test_storage_config.py` |
| ChromaDB tests | `pytest tests/integration/test_chromadb.py tests/unit/test_vector_store.py tests/unit/test_vector_store_config.py` |
| Scripts end to end | `pytest tests/integration/test_process_documents_script.py tests/integration/test_search_script.py` |
| One file | `pytest tests/unit/test_embedding_service.py` |
| Show skipped tests and why | `pytest -rs` |
