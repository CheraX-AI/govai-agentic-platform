# GovAI AI Platform: commands

Everyday commands for the AI platform: the knowledge service (RAG) and the agent
service. Run every command from the **repository root** in PowerShell, unless a step
says otherwise.

```text
Browser â”€â”€â–º agent-chat (Chainlit, :8502) â”€â”€â–º knowledge-service (internal) â”€â”€â–º ChromaDB
                    â””â”€â”€â–º NVIDIA LLM                          â””â”€â”€â–º NVIDIA embeddings
```

Details: [agent-service/README.md](services/agent-service/README.md) and
[knowledge-service/rag/README.md](services/knowledge-service/rag/README.md).

## 1. One-time setup

```powershell
# Settings files (fill in the keys; never commit them)
Copy-Item .env.example .env
Copy-Item ai-platform/services/agent-service/.env.example ai-platform/services/agent-service/.env
Copy-Item ai-platform/services/knowledge-service/rag/.env.example ai-platform/services/knowledge-service/rag/.env
```

`knowledge-service/rag/.env` needs an NVIDIA API key (build.nvidia.com) for the
embeddings. `agent-service/.env` needs the Azure OpenAI endpoint, API key, and
deployment name (`LLM_MODEL`) for the chat model.

## 2. Use both compose files (once per terminal)

The AI services live in `ai-platform/docker-compose.ai.yml`, next to the shared root
`docker-compose.yml`. Tell Docker Compose to use both, so every command below stays short:

```powershell
$env:COMPOSE_FILE = "docker-compose.yml;ai-platform/docker-compose.ai.yml"
```

On macOS or Linux: `export COMPOSE_FILE=docker-compose.yml:ai-platform/docker-compose.ai.yml`

## 3. Run the platform

| Task | Command |
| --- | --- |
| Start (build if needed) | `docker compose up -d --build knowledge-service agent-chat` |
| Open the chat | http://127.0.0.1:8502 |
| Status | `docker compose ps` |
| Logs | `docker compose logs -f agent-chat knowledge-service` |
| Restart after a code change | `docker compose up -d --build knowledge-service agent-chat` |
| Stop | `docker compose stop agent-chat knowledge-service` |
| Start LangGraph Studio too | `docker compose --profile studio up -d agent-studio`, then open https://smith.langchain.com/studio/?baseUrl=http://127.0.0.1:2024 |

ChromaDB and SeaweedFS start automatically with `up`.

## 4. Add documents

Documents go in three steps: **upload** the PDF to SeaweedFS, **process** it (extract,
chunk, embed, store in ChromaDB), then **search** to check it. Processing works in memory
and writes no files.

Upload runs on your machine, because it reads the PDF from your disk. In the
`ai-platform/services/knowledge-service/rag` folder, with its `.venv` active:

```powershell
python scripts/upload_documents.py --department-id IRD --service-id TIN_REGISTRATION --document-type service_guideline --file "C:\docs\TIN_guide.pdf"
```

Process and search run in Docker, from the repository root:

| Task | Command |
| --- | --- |
| Process (dry run: count only) | `docker compose run --rm knowledge-service python scripts/process_documents.py --department-id IRD --service-id TIN_REGISTRATION --document-type service_guideline --dry-run` |
| Process (embed and store) | `docker compose run --rm knowledge-service python scripts/process_documents.py --department-id IRD --service-id TIN_REGISTRATION --document-type service_guideline --title "Obtaining a Taxpayer Identification Number (TIN)"` |
| Search | `docker compose run --rm knowledge-service python scripts/search_documents.py "How do I register for a TIN?" --top-k 3` |

Replace `IRD`, `TIN_REGISTRATION`, and the title with the department, service, and title
of your document.

## 5. Check that it works

| Check | Command | Expected |
| --- | --- | --- |
| Knowledge service is healthy | `docker compose ps knowledge-service` | `(healthy)` |
| Chat is up | `(Invoke-WebRequest http://127.0.0.1:8502 -UseBasicParsing).StatusCode` | `200` |
| Knowledge service is internal | `curl.exe -s -m 3 http://127.0.0.1:8020/health` | fails (not reachable from your machine) |
| Agent reaches the knowledge service | `docker exec govai-agent-chat python -c "import httpx; print(httpx.get('http://knowledge-service:8020/health').text)"` | `{"status":"ok"}` |

Then ask a full question in the chat, for example "What documents do I need for a TIN?".
The answer lists its sources.

## 6. Run the tests

Each service has its own virtual environment. From the service folder, with its `.venv`
active:

| Service | Folder | Command |
| --- | --- | --- |
| Agent | `ai-platform/services/agent-service` | `pytest` |
| Knowledge (RAG) | `ai-platform/services/knowledge-service/rag` | `pytest` |
| Offline only (agent) | `ai-platform/services/agent-service` | `pytest --ignore tests/test_llm_live.py --ignore tests/test_rag_live.py` |
| Offline only (RAG) | `ai-platform/services/knowledge-service/rag` | `pytest tests/unit` |

Tests that need NVIDIA, SeaweedFS, or ChromaDB are skipped when those are not available;
`pytest -rs` shows why.

## Troubleshooting

| Problem | Fix |
| --- | --- |
| `docker compose` does not know `agent-chat` | Run step 2 in this terminal |
| Chat says "not configured: ... is required in .env" | Add the named setting to `agent-service/.env`, then restart |
| Chat says "cannot answer right now" | `docker compose logs knowledge-service`; usually ChromaDB is down or `rag/.env` is incomplete |
| `knowledge-service` never becomes healthy | `docker compose logs knowledge-service` |
| Port 8502 is in use | Stop the other program, or `$env:AGENT_CHAT_PORT = "8503"` before `up` |
| Upload fails with `InternalError` | SeaweedFS has no free volume slots; ask the infrastructure owner to raise its volume limit |

## GA-218: mask citizen identifiers before external AI calls

Both Python services install one standard-library policy from `shared/` through
their existing requirements files. Run `pip install -r requirements.txt` from each
service directory. There is no reversible placeholder map and no masking-off flag.

### Outbound inventory and enforcement

| Operation | Current caller | Last masking boundary |
| --- | --- | --- |
| Answer generation, normal/stream/async stream | Agent knowledge agent | `app/llm/provider.py` |
| Intent classification | Agent `app/intent/router.py` | Same provider wrapper |
| Context extraction and follow-up search rewriting (GA-194) | Agent `app/context/extractor.py` | Same provider wrapper |
| Older-turn summary | Agent `app/context/summarizer.py` | Same provider wrapper |
| Search-query embedding | Knowledge `embed_query()` | `call_with_retry()` |
| Ingestion passage embedding, including document title | Knowledge `embed_chunks()` | Same embedding retry boundary |

Current Dev uses Azure-compatible Chat Completions for generation and NVIDIA for
embeddings. Protect both; do not assume the generation endpoint is NVIDIA. No
separate evaluator or structured-formatting provider call was found in this
inventory. New provider calls must use these boundaries and add outbound tests.

The chat boundary masks every message, including system-embedded retrieved text,
source labels, earlier citizen/assistant turns and conversation context. It also
masks JSON-shaped invocation labels/metadata, including values under explicit
identifier field names even when their number format is unfamiliar. Colliding
redacted metadata keys fail closed instead of silently overwriting a value.
History and summaries are masked
before shortening so identifiers are not cut into unrecognizable fragments.
Unsupported non-text content fails before an AI request is sent.

The retrieval client sends a masked question, emits only its length in its input
trace hook and does not propagate remote error-body text. The knowledge service
independently masks every query/passage before its first external embedding call;
retries use that safe copy. Provider failure summaries retain fixed categories and
HTTP statuses rather than arbitrary bodies or unrecognized error-code text.

### Rules, false positives and limits

`shared/govai_privacy.py` replaces old/new Sri Lankan NIC-shaped values, common
one-letter/seven-digit passport values, labeled alphanumeric passport values,
Sri Lankan domestic/country-code phones, international `+`/`00` phones and email
addresses with `[NIC]`, `[PASSPORT]`, `[PHONE]` and `[EMAIL]` respectively. It covers
common spacing/punctuation, Unicode decimal digits and mixed-language surrounding
text. Email matches take precedence over identifier-like substrings inside them.

These are privacy detection rules, not identifier validity checks. A reference
such as `A1234567`, an official contact number or a NIC-shaped non-personal number
can be masked too. Tests preserve ordinary fees, dates, short form references and
English/Sinhala/Tamil guidance. New formats require reviewed synthetic fixtures.
Unlabeled foreign passport formats, names, addresses, arbitrary account numbers,
encoded identifiers, OCR and every possible obfuscation are not comprehensively
covered. Do not interpret passing fixtures as a guarantee that all PII is detected.

Original in-process messages/documents are not mutated by this outbound change.
GA-219 must separately validate encrypted persistence, context caches, retention
and telemetry. Whole-graph Studio/Chainlit tracing can capture inputs before
this provider boundary; use synthetic data only until those paths are reviewed.
Provider credentials still travel only as
required provider authentication; no original-value lookup map is sent to a model.

### Reproduce offline checks

From `ai-platform/services/agent-service`:

```powershell
python -m pytest tests ../../shared/test_privacy.py --ignore=tests/test_llm_live.py --ignore=tests/test_memory_live.py --ignore=tests/test_rag_live.py
```

From `ai-platform/services/knowledge-service/rag`:

```powershell
python -m pytest tests/unit ../../../shared/test_privacy.py
```

The new boundary tests use real ChatOpenAI/NVIDIA SDK serialization with intercepted
HTTP transports. They cover normal/stream/async answers, intent, rewrite/context,
summaries, query/passage/title embeddings and retries/errors without AI credentials
or real citizen data. CI runs them with the existing Python jobs on relevant pushes
and pull requests; separate model-dependent evaluations belong to GA-223.

The local regression suites and an installed-wheel smoke check have passed during
development. A full Docker image build and GitHub CI for this uncommitted branch
still require verification; source checks are not a substitute for either.

### Shared Docker build context

Both images now build from `ai-platform/`, so `shared/` is included. Compose and both
image-publishing workflows are updated. External builders must use the same context:

```powershell
docker build -f ai-platform/services/agent-service/Dockerfile ai-platform
docker build -f ai-platform/services/knowledge-service/rag/Dockerfile ai-platform
```

The parent `.dockerignore` excludes private settings, local environments and runtime
state from the build context. No VM, Kubernetes, broker or database changes are
needed to review this source change. Deploy only after the remaining safety work
and the deployment team's acceptance.
