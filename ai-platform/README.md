# GovAI AI Platform: commands

Everyday commands for the AI platform: the knowledge service (RAG) and the agent
service. Run every command from the **repository root** in PowerShell, unless a step
says otherwise.

```text
Browser ──► agent-chat (Chainlit, :8502) ──► knowledge-service (internal) ──► ChromaDB
                    └──► NVIDIA LLM                          └──► NVIDIA embeddings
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
The GA-219 section below describes storage and API telemetry safeguards separately.
Standalone Studio/Chainlit development tools are restricted to synthetic data:
they do not run through the citizen API privacy middleware. Provider credentials
still travel only as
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

Run the same quality checks from either Python service directory:

```powershell
python -m pip install ruff==0.17.6 mypy==2.4.1
python -m ruff check .
python -m mypy . --explicit-package-bases --ignore-missing-imports
```

Explicit package bases keep each namespace under `app` and prevent the same file
being discovered under two module names. Lint and type checks now block CI on
failure. Intentional exceptions are documented at the exact affected lines:
privacy boundaries contain unexpected failures without logging private tracebacks,
Pydantic validators retain their validation-error contract, and the AST-only tests
execute selected repository definitions. There are no blanket rule exclusions.

The GA-218 local regression suites, installed-wheel check and both Docker builds
passed during development, including offline tests inside the built images.
GitHub CI is a separate acceptance check after pushing; local tests do not replace it.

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

## GA-219: storage, diagnostics and retention

### Data locations and boundaries

| Location | Representation and access |
| --- | --- |
| Auth/core chat gateway | Authenticated forwarding; existing citizen ownership and service authentication remain required |
| Agent PostgreSQL conversation titles and turns | Original text encrypted with the existing AES-256-GCM key ring; authenticated owner checks precede history access |
| Agent PostgreSQL checkpoint blobs and pending writes | Masked derived context, encrypted before storage, including scalar channels |
| Checkpoint metadata | Framework progress and turn UUIDs only; request bodies, headers and arbitrary metadata are discarded |
| Python API logs | Reviewed fixed event names, bounded counts/timings and safe request IDs; unknown text, exceptions and arbitrary extras are discarded |
| Citizen API tracing | LangSmith tracing disabled for the request, including explicit parent tracing; environment OpenTelemetry export disabled |
| HTTP chat/retrieval responses | `Cache-Control: no-store` and `Pragma: no-cache` |
| Redis | No Redis client or chat cache is wired into the inspected flow; no Redis integration test is claimed |

Original messages exist in authorized service memory while requests run. Outbound
AI operations still use GA-218 masking. Knowledge ingestion retains approved source
documents under its existing storage design; this change does not encrypt that
document store or establish a citizen-upload storage policy.

The checkpoint adapter addresses LangGraph's primitive-value inlining: strings,
numbers and null values must also pass through the encrypted blob serializer.
Plaintext checkpoint blobs and checkpoints without the new privacy-version marker
are rejected. Unreadable derived memory is cleared and rebuilt from encrypted
conversation turns through the existing recovery path. This does not rewrite old
backups. Before rollout, stop chat writers and preview legacy cache cleanup:

```powershell
python scripts/prune_memory.py --legacy-checkpoints
```

Use the owner job environment described below. Add `--apply` only after reviewing
the count; repeat until no eligible threads remain. This clears legacy/orphan
checkpoint rows in batches, including older inline JSON values, while preserving
encrypted source conversations. Run this maintenance before starting the new
runtime, not concurrently with chat writers. Review backup retention separately.

The current persistence implementation lives in agent-service, although GA-219's
story mentions core-service. Reuse that existing encryption and ownership design;
do not introduce a second plaintext conversation store in core-service.

### Retention, invalidation and keys

The existing memory window keeps at most 20 answered turns plus up to 10 waiting
for summarization. Replay expiry remains controlled by
`AGENT_MEMORY_REPLAY_SECONDS` (0–3600 seconds). These bounds do not expire source
conversation records by age. Conversation deletion already clears derived
checkpoints and rejects stale state through turn/attempt fencing.

An owner-run retention command now previews up to 500 eligible conversations:

```powershell
python scripts/prune_memory.py --days 30
```

Run from agent-service with `AGENT_MEMORY_OWNER_DATABASE_URL` injected into the job
environment by secret management. `30` is an example, not an approved policy.
Only after reviewing the count and agreeing a retention period, add `--apply` to
delete eligible source conversations and their checkpoint rows in one transaction.
Recent pending turns receive a ten-minute grace; locked conversations are skipped.
Deletion is irreversible without a separately retained backup. Operators must
schedule/repeat bounded batches and define backup retention; no schedule or server
job is installed by this branch. Local disposable PostgreSQL tests cover locking,
cascades and rollback; production execution still needs an agreed retention policy.

Use `AGENT_MEMORY_DATA_KEY`, `AGENT_MEMORY_DATA_KEY_ID` and
`AGENT_MEMORY_OLD_DATA_KEYS` through secret management. The existing
`scripts/reencrypt_memory.py` handles rotation with the owner connection. Keep old
keys until retained live rows and required backups are accounted for. Missing,
invalid or incorrect keys fail safely; no plaintext fallback is introduced.

### Design references and validation limits

The supplied *Agentic Design Patterns* book informs the separation of persistent
and short-term memory (chapter 8, PDF page 130), layered controls (chapter 18,
PDF pages 284–286) and repeatable evaluation (chapter 19, PDF page 304). Its general
input/output logging advice is deliberately narrowed to content-free diagnostics
for GovAI. No extra external guardrail model receives original citizen text.

Unit tests inspect SQL-bound values and exercise debug/error logging, tracing
suppression, safe API validation failures and cross-owner conversation regressions.
The additional PostgreSQL suite uses real database roles, schema, graph and
encryption. It covers masked/encrypted checkpoints, original encrypted source
turns, restricted runtime privileges, legacy recovery/cleanup, retention dry runs,
active/locked records and transaction rollback. All fixtures are synthetic.

From the repository root, with local Docker running:

```powershell
docker build `
  -t govai-agent-privacy-check:local `
  -f ai-platform/services/agent-service/Dockerfile ai-platform
python ai-platform/services/agent-service/scripts/check_privacy_postgres.py `
  --image govai-agent-privacy-check:local
```

The runner creates an internal Docker network, publishes no ports and uses a
temporary PostgreSQL 16 data directory. Trust authentication exists only inside
that disposable test network; it is not deployment guidance. A cluster marker
and explicit test flag guard database setup. The runner removes only its generated
test containers/network afterward and never reads real `.env` files. Ordinary unit
runs skip these tests. Python CI includes a separate job for this acceptance suite;
remote execution remains unverified until the GA-219 changes are pushed.

Redis is absent rather than tested. Standalone Studio/Chainlit, externally
installed telemetry agents and deployment-level log collectors need separate
review before receiving citizen data. GA-220 through GA-223 still require their
own implementations and acceptance. No shared server changes are made here.
