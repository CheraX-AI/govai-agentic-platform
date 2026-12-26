# GovAI AI Platform: commands

Everyday commands for the AI platform: the knowledge service (RAG) and the agent
service. Run every command from the **repository root** in PowerShell, unless a step
says otherwise.

```text
Browser ──► agent-chat (Chainlit, :8502) ──► knowledge-service (internal) ──► ChromaDB
                    └──► Amazon Bedrock chat model           └──► Cloudflare Workers AI embeddings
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

The two services use different providers. `agent-service/.env` needs the Amazon Bedrock
OpenAI-compatible endpoint (`LLM_ENDPOINT`, ending in `/v1`), a Bedrock API key
(`LLM_API_KEY`) and the model ID (`LLM_MODEL`, e.g. `qwen.qwen3-vl-235b-a22b-instruct`).
`knowledge-service/rag/.env` needs the Cloudflare Workers AI endpoint
(`EMBEDDING_ENDPOINT`, `https://api.cloudflare.com/client/v4/accounts/<id>/ai/v1`), a
Workers AI API token (`EMBEDDING_API_KEY`), the model (`EMBEDDING_MODEL`,
`@cf/qwen/qwen3-embedding-0.6b`) and its vector size (`EMBEDDING_DIMENSIONS=1024`).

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

Tests that need Bedrock, Cloudflare, SeaweedFS, or ChromaDB are skipped when those are not available;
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

Current Dev uses Amazon Bedrock (OpenAI-compatible Chat Completions) for generation
and Cloudflare Workers AI for embeddings. Protect both. No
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

The new boundary tests use real ChatOpenAI/OpenAI SDK serialization with intercepted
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
remote execution results must be checked separately from local test results.

Redis is absent rather than tested. Standalone Studio/Chainlit, externally
installed telemetry agents and deployment-level log collectors need separate
review before receiving citizen data. GA-220 through GA-223 still require their
own implementations and acceptance. No shared server changes are made here.

## GA-220: instruction boundaries and local injection screening

The Knowledge Agent previously combined retrieved passages and remembered context
with its system instructions. `agent-service/app/agents/knowledge_agent/prompts.py`
now keeps fixed application policy in the system message and puts reference data
in a separate user message. Source titles, passages and summaries cannot create
new system/developer messages. Earlier history accepts only human and assistant
text; replayed tool calls, extra metadata and other message roles are discarded.
The prompt version is `v13`, including the optional GA-222 answer contract.

`agent-service/app/llm/safety.py` contains bounded local screening rules shared by
the graph and standalone Knowledge Agent. The input-safety node runs before
intent classification, context rewriting, retrieval and answer generation. Known
instruction overrides, role spoofing, secret extraction and selected tool-abuse
patterns receive a fixed refusal without an external call. English screening and fixed English safety replies are implemented for this
sprint. Sinhala, Tamil and transliterated attack rules, localized replies and
native-speaker review are deferred to Sprint 3.

The rules inspect a normalized copy, preserving original citizen text. Up to two
bounded decoding rounds handle HTML entities, URL encoding and Base64 instructions;
it never executes decoded content. Text longer than 32,000 characters and excessive
encoded candidates are rejected. Explicit quoted explanation questions are
handled separately, while instructions outside those quotes are still screened.
These rules are not a comprehensive semantic attack detector: novel wording,
other encodings, deeper encoding layers and unfamiliar transliterations may be missed,
and legitimate security discussions may be flagged. Preserve regression examples
for misses and false positives; do not interpret a negative result as trusted text.

Retrieved passages, document titles and file labels are screened before answer
generation. Suspect chunks are excluded whole, with source identifiers and the
remaining evidence unchanged. If all retrieved chunks are rejected, the answer
model is skipped and a fixed English response is returned. Suspicious remembered
turns are not replayed, and suspicious derived context is omitted as a whole.
Existing encrypted source storage remains subject to GA-219 retention controls.

The intent router, context extractor and summarizer already use fixed system
instructions followed by a user message containing their input data. Regression
tests inspect their actual SDK request bodies, as well as normal and streaming
answer requests, using an intercepted local transport. Fixtures include direct
English instructions, forged role headers, encoded instructions and benign quoted
examples. Other-script text remains in transport and role-separation tests only;
that does not establish multilingual attack detection. No live model, real personal data or
external credentials are required for these tests.

From `ai-platform/services/agent-service`:

```text
python -m pytest tests/test_input_safety.py tests/test_prompt_trust.py
python -m pytest tests/test_english_safety.py
python -m pytest tests/test_knowledge_prompts.py tests/test_workflow.py
python -m pytest tests/test_output_safety.py tests/test_streaming.py
python -m pytest tests/test_cancellation.py tests/test_conversations_api.py
```

The versioned English corpus pairs recognizable override, extraction, forged-role,
encoded and mixed-request attacks with legitimate service questions, scam reports,
negative warnings, quoted explanations and topic changes. It tests capitalization,
actual graph routing, intercepted SDK payloads, retrieved evidence and remembered
context. English command rules respect sentence boundaries so a benign command
and a separate negative warning do not become one supposed attack. Explanation
handling removes only the quoted example from the inspection copy; asking to
execute it keeps the original text in scope for screening. Benign encoded examples
are not decoded into commands after the explanation has been recognized.

These expected outcomes describe the synthetic corpus, not a measured detection
rate for real citizens or unseen adversarial inputs. New misses and false positives
must become regression fixtures. Sinhala/Tamil attack detection, localized safety replies and native-language
review are deferred to Sprint 3. GA-218 multilingual PII masking stays unchanged.

This stage verifies message construction, not model resistance to every attack.
Document tags and user roles do not make hostile text harmless. GA-220 remains
in progress: broader adversarial/false-positive evaluation, native-language review
and action/URL validation coordinated with GA-289 still need
implementation or acceptance. No executable tools are attached by the tested
calls; this does not certify every interactive action in the wider application.
Relevance and factual grounding remain separate GA-221/GA-222 work.

### GA-289 coordination boundary

The teammate handoff reports GA-289 at research stage: GA-292 is intended to
prepare reviewed resource records, and GA-296 must finalize the action contract
and independent backend resolution. Its proposed presentation version 2 is an
illustration, not a supported schema. Do not implement against those field names.

This checkout has a text-only agent response and no presentation validator or
GA-289 preview cards. Regression tests verify that unknown structured action
fields are not serialized by that response and structured stream events release
only an error. The teammate's UI fallback and disabled preview actions cannot be
verified here. Ordinary HTTPS links remain possible in answer text; these tests
do not certify their destinations or make every rendered link non-clickable.

Future integration must resolve and authorize records server-side before any
action is exposed, including during streaming. Model-supplied IDs, URLs and
verification flags do not establish trust. Missing, stale, unauthorized or
unverified evidence must not create an action, and an address alone must not
create a precise map pin. Integration acceptance remains pending GA-292/GA-296.

### Output release and streaming

The provider holds a response until generation finishes and local output checks
pass. Recognizable active HTML, unsafe URI schemes, Markdown images, private-key
headers and internal policy headers are rejected with content-free errors. Checks
use bounded entity/percent decoding and a normalized inspection copy; accepted
text is not rewritten. Unexpected model tool calls and responses marked truncated
or content-filtered are not released. Citation cleanup is checked again because
removing a marker must not assemble an unsafe link.

The graph also checks parsed intent replies before they can become successful
conversation turns. Provider failures produce a fixed reply rather than leaked
model text. Replayed answers and history responses receive current display checks
without changing the encrypted stored records.

The NDJSON transport independently buffers custom text events until final answer
validation succeeds. It releases at most one combined `text` event followed by
`complete`; advice with no text events still uses `complete`. Late errors,
rejected content or mismatched final text emit only an `error` event. Cancellation
continues to close the upstream iterator even before the first displayed text.
Incomplete streams are never returned as successful answers.

This deliberately delays the first displayed text until generation and checks
finish. It adds no safety-model call, but changes perceived streaming latency;
live latency and proxy behavior still require deployment acceptance. Local timing
checks measure validator CPU time separately from model generation.

These are conservative pattern checks, not a complete HTML sanitizer, malware
detector, semantic safety classifier or secret detector. Benign code examples may
be rejected, and novel encodings or disclosures may be missed. An accepted HTTPS
link is not certified official: verified destinations remain GA-289 coordination.
The UI must retain its safe Markdown/HTML rendering policy. Do not claim all
output is safe or factually grounded because these local checks passed.

Screening adds no model calls or network requests. Performance checks should
measure questions and representative retrieval batches separately from live
provider latency. Report median and slower-request timings rather than using
flaky wall-clock assertions in unit tests. A required safety check must not be
bypassed to meet a latency target.


## GA-221: English retrieval relevance preparation

The inspected collection configuration uses cosine distance: lower is closer;
`similarity = 1 - distance`. `Retriever` already restricts searches to `published`
documents and supports `max_distance`. The agent's sync and async HTTP clients
now pass an optional measured cutoff, then independently reject out-of-range,
non-finite or inconsistent scores and missing publication/revision/model metadata.
The model identity comes from the retrieval response envelope, not a chunk field.
The content-based `document_id` identifies a PDF revision; it does not prove that
its contents are current, legally correct or approved by a government authority.

No score has been selected or installed. These non-secret agent settings are optional:

| Setting | Meaning |
| --- | --- |
| `KNOWLEDGE_MAX_DISTANCE` | Measured finite cosine-distance limit, greater than 0 and at most 2 |
| `KNOWLEDGE_EMBEDDING_MODEL` | Exact embedding model returned by retrieval (`@cf/qwen/qwen3-embedding-0.6b`); required with the cutoff |

With no cutoff, existing non-empty retrieval remains compatible and is **not**
calibrated GA-221 acceptance. Empty retrieval now returns the existing
`INSUFFICIENT_KNOWLEDGE_REPLY` without answer generation in plain and streamed
paths. With the gate enabled, missing or mismatched metadata also leaves no usable
evidence. Greetings and graph memory routing are unchanged; service follow-ups
retain existing query rewriting and active-service context. Passing evidence uses
the existing answer prompt and formatting. This gate adds no model/network call.

`tests/relevance_english.json` contains 16 draft questions: 8 relevant, 4 unrelated
and 4 borderline. Expected handbook passages include PDF page/section references
and SHA-256 file identities. They are test expectations, not verified legal advice.
Both handbooks are unofficial compilations; their approval and presence in the
new collection still require team review. Questions labelled unrelated are negative
only for this two-handbook scope, not proof about every document in a larger corpus.
Overlapping land/TIN questions and unresolved fees/turnaround times are explicitly
borderline. Topical similarity alone does not establish factual support (GA-222).
No question fixtures contain real citizen personal data or invented retrieval scores.

Local deterministic checks, from `ai-platform/services/agent-service`:

```text
python -m pytest tests/test_relevance.py tests/test_knowledge_rag_client.py
python -m pytest tests/test_knowledge_agent.py tests/test_request_deadline.py
```

After re-embedding with Cloudflare `@cf/qwen/qwen3-embedding-0.6b` (1024 dimensions)
into a new collection, use the new collection only. Do not compare new query vectors
with an older NVIDIA or Azure collection. Record the actual model,
collection snapshot, document IDs, chunk IDs/pages, publication state and raw
cosine distances for each reviewed question. Use fresh held-out paraphrases too;
do not choose and claim validation on the same examples. Report false acceptances,
false rejections and borderline decisions. If useful and irrelevant score ranges
overlap, a single cutoff may be insufficient; document this instead of hiding it.

`scripts/evaluate_retrieval.py` evaluates saved observations entirely offline:

```text
python scripts/evaluate_retrieval.py --results measured-results.json --max-distance MEASURED_VALUE
```

The observations JSON has `metric` (`cosine_distance`), `embedding_model`,
`collection` and `cases`. Each case has the fixture's `id` and `results`; each
result has `distance`, `document_id` (PDF content hash), `page_number` and
`publication_status`. Include every case exactly once, even if its results are
empty. Use reviewed synthetic questions only; omit passage text and request data.
The diagnostic report compares selected document/page evidence and counts errors.
It does not select or write deployment settings, approve documents, validate claim
truth, or turn the draft fixture into acceptance. Review borderline cases manually.

Pending: team review of expected passages and approved corpus, new-collection
measurements, cutoff calibration, held-out evaluation and deployment acceptance. Sinhala/Tamil relevance evaluation
is deferred to Sprint 3. No VM, private configuration or paid API was used here.


## GA-222: opt-in extractive grounding checks

This is a conservative local implementation, not completed production acceptance.
`AGENT_GROUNDING_ENABLED` defaults to `false`; only `true` or `false` is accepted.
Enabling it requires the GA-221 configured retrieval cutoff. No environment values
or deployed services were changed. Legacy answers retain their existing behavior
while the feature is off, so these checks must not be described as already
protecting every production answer.

When enabled, the Knowledge Agent requests internal JSON claims with passage text
and retrieved chunk IDs. Fixed trusted instructions describe the contract; actual
chunk IDs stay in the lower-trust evidence channel. Duplicate/unknown JSON fields,
fabricated IDs, missing references, repeated source identities and unsupported
claims produce the existing insufficient-information reply. The prompt version is
`v13`. No second LLM call or external grounding service is added.

The first validator requires each claim to match an entire retrieved passage,
allowing whitespace differences only. This retains nearby conditions and negation
and prevents an invented fee, date or contact from passing merely because it cites
a real source. It does **not** support natural-language paraphrase verification.
When enabled, answers are extractive source passages with numeric citations, which
changes the normal generative answering style. Review that behavior before rollout.

Evidence must carry `publication_status=published`, a document/revision ID, title,
positive PDF page and `verification_status=reviewed`. Review status comes from the
trusted knowledge-service record, never from an LLM `verified` flag. The retriever
passes optional `document_date`, `valid_until` and `verification_status` metadata
through without creating review approvals or guessing dates. Expired, malformed,
future-dated or explicitly conflicting/stale evidence falls back. Missing document
dates are flagged in the displayed answer, not interpreted as current approval.
The existing ingestion pipeline does not yet establish these review fields for all
records; the corpus owners must define and populate the approved review workflow.

The server builds public source numbers, titles and pages from the actual matched
records. The agent API and NDJSON completion return those existing chat-contract
fields; model-supplied titles, page numbers or URLs are not accepted. Citations are
attached only to the exact matching final reply, never a previous reply. Provider
JSON and unchecked partial text are not streamed to the client. Rejected drafts
release only the safe fallback; failed/truncated providers retain GA-220's errors.

Active content and arbitrary destinations are rejected even if copied from a
passage. Map, contact, form and official-link actions remain pending GA-289's
independent record resolver. No action becomes trusted from an ID or a boolean.
The current conflict check catches explicit conflict metadata and differing simple
LKR/Rs fee sets across claims. It is intentionally conservative and can reject
legitimate different fee types; it is not comprehensive semantic conflict detection.

Local checks, from `ai-platform/services/agent-service`:

```text
python -m pytest tests/test_grounding.py
python -m pytest tests/test_api.py tests/test_streaming.py tests/test_output_safety.py
```

Tests use synthetic records and intercepted real SDK serialization, including sync,
async and streamed responses. They cover fabricated references, changed values,
missing provenance, whole-passage/negation preservation, stale metadata, unsafe
content and destination rejection, source-number mapping and late-release behavior.
No actual model resistance or production latency is certified by these tests.

Pending acceptance: reviewed source metadata and freshness ownership, semantic
paraphrase/claim coverage and broader conflict evaluation, live model contract
compliance, GA-221 calibration, GA-289 integration, and end-to-end browser rendering.
Encrypted citation snapshots now accompany newly saved grounded answers (see
below). Historical references are explicitly labelled as not reverified; they do
not establish current document approval or freshness. Sinhala/Tamil evaluation remains Sprint 3 work. This mode stays
off until the remaining data/contract and product decisions are reviewed.


### English paraphrase evaluation baseline

`agent-service/tests/grounding_english.json` contains 28 fictional examples across
age eligibility, fees/refunds, permit conditions, deadlines, processing time,
required documents and approval authority. Each group includes a complete copy,
a supported rewrite and two misleading changes. Labels are draft synthetic
expectations requiring team review, not claims about actual government services.

From `ai-platform/services/agent-service`, run:

```text
python -m scripts.evaluate_grounding
python -m pytest tests/test_grounding_evaluation.py
```

The current extractive baseline accepts seven copies, rejects fourteen unsupported
answers and also rejects seven supported paraphrases. The last count is a known
functionality gap, not a successful semantic validation result. A zero exit code
only means no unsupported answer was accepted in this diagnostic run; it does not
mean paraphrase support is finished. The report shows all four outcome counts.

A future candidate can be evaluated using saved decisions without integrating it
into the runtime or calling an external service:

```text
python -m scripts.evaluate_grounding --results candidate-decisions.json
```

The input schema is `{"validator":"candidate-name","fixture_sha256":"<digest>",
"cases":[{"id":"age-copy","accepted":true},...]}`. Include exactly one boolean
decision for every fixture ID. Use the fixture digest printed by the baseline
report; modified cases or labels require a new evaluation. Duplicate, missing or
unknown cases, stale fixture digests and coerced booleans are rejected. Reports
print counts and case IDs only. Invalid input exits 2; accepting any unsupported
claim exits 1. The input must contain synthetic decisions, not citizen content.

These tools do not change runtime validation, enable grounding or select a model.
Saved decisions alone do not prove that a candidate generated them correctly.
Before selecting a semantic validator, independently review the labels, expand
the cases and test a held-out set. Measure actual integration behavior, missed
unsupported claims, false rejections and response time. A second generative-model
opinion, shared words or matching numeric values alone must not be treated as proof
that an answer preserves all source conditions. No production-latency or general
semantic-safety claim follows from these offline examples. General paraphrases
remain rejected by the runtime until a suitable approach is implemented and tested.

### Local semantic-model comparison (6 December 2026)

The paraphrase fixtures are synthetic, not derived exclusively from the two
available handbooks. `grounding_english.json` has 28 development examples;
`grounding_english_holdout.json` has 24 separate examples prepared before scoring
them. Both sets have draft labels requiring independent review. Once examined,
the separate set is no longer an untouched holdout for future tuning. Collect
fresh held-out examples before evaluating a revised approach.

Neither set establishes accuracy on the complete GovAI collection. As the planned
document collection grows, GA-221 retrieval evaluation and GA-222 answer validation
must include reviewed examples from every approved document, different service
types, conditional answers, conflicting versions and unsupported questions. The
earlier two-handbook retrieval fixture is a starting set, not corpus acceptance.
Do not derive runtime rules or a universal threshold from those two PDFs.

`agent-service/scripts/benchmark_grounding.py` compares a predownloaded local
three-class entailment model with the real fixture evaluator. It supports the
official `cross-encoder/nli-MiniLM2-L6-H768` and `cross-encoder/nli-deberta-v3-base`
quantized AVX2 ONNX files. Optional experiment packages were `onnxruntime==1.32.0`
and `tokenizers==0.23.3`; they were installed only in the workspace test environment,
not added to application requirements or images. No citizen data, live model API,
VM, credentials or paid embedding operations were involved.

The local model directory contains `model.onnx`, `tokenizer.json`, `config.json`
and `manifest.json`. The manifest identifies the model, full repository revision
and SHA-256 hashes of those three files. The runner verifies hashes and the exact
contradiction/entailment/neutral label order before loading. Hashes establish
consistency with the supplied manifest, not independent authenticity of a model.
Only use reviewed model artifacts from the named official repositories; no remote
Python or automatic downloads run in this tool. Oversized token pairs are rejected
without truncation, and malformed model results fail the experiment.

From the agent-service directory, with the optional packages installed locally:

```text
python -m scripts.benchmark_grounding --model-directory <local-model-folder> --threshold 0.9
python -m scripts.benchmark_grounding --model-directory <local-model-folder> --threshold 0.9 --bidirectional
python -m scripts.benchmark_grounding --model-directory <local-model-folder> --threshold 0.9 --bidirectional --fixture tests/grounding_english_holdout.json
python -m pytest tests/test_grounding_benchmark.py tests/test_grounding_evaluation.py
```

The threshold `0.9` was an experimental comparison point, not a calibrated runtime
cutoff. Directional mode asks whether the passage entails the answer. Bidirectional
mode also asks whether the answer entails the complete passage, to help detect
omitted qualifications. Neither method establishes full factual equivalence.

Observed results, CPU execution with one inference thread and three repeats per
example; valid rewrite counts below exclude exact copied passages:

| Candidate / mode | Fixture | Valid rewrites accepted | Unsupported answers accepted | Median / p95 ms per pair |
| --- | --- | --- | --- | --- |
| MiniLM, directional | Development | 7/7 | 4/14 | 33.0 / 77.5 |
| MiniLM, bidirectional | Development | 4/7 | 2/14 | 52.0 / 108.1 |
| MiniLM, bidirectional | Separate examples | 3/6 | 1/12 | 56.1 / 163.3 |
| DeBERTa, bidirectional | Development | 7/7 | 2/14 | 143.2 / 302.1 |
| DeBERTa, bidirectional | Separate examples | 6/6 | 1/12 | 139.4 / 339.9 |

MiniLM revision: `b95119ce93d3e065de6214e38cd4a97b0f2f2c6d`.
DeBERTa revision: `6c749ce3425cd33b46d187e45b92bbf96ee12ec7`.
Reports also record tokenizer/model/config hashes and fixture digests. Startup
excluding dependency imports and file hashing was approximately 0.25-0.29 seconds
for MiniLM and 1.19-1.27 seconds for DeBERTa. Pair timings include tokenization and
classification and, in bidirectional mode, both directions. These short synthetic
inputs do not measure full request latency, loaded-server concurrency, long RAG
passages or university VM performance; multi-claim answers require further checks.

Both candidates failed safety examples. MiniLM's forward mode missed a permit
condition, a guarantee, working/calendar-day distinction and both/either distinction.
Its bidirectional mode still missed the latter two and an age exemption boundary.
DeBERTa accepted an altered deadline and age boundaries even with high entailment
scores. Raising a threshold on these observed examples is not a demonstrated fix.
Both candidates remain excluded from runtime; the existing extractive validator
and disabled-by-default grounding setting are unchanged.

The next experiment below adds explicit critical-fact comparisons alongside the
semantic candidate. Independent label review, broader qualification handling and
new adversarial cases are still needed. Do not treat number equality, source
citation presence or model agreement as proof of full support. No general
paraphrase validator or additional model service is approved by these experiments.

### Critical-fact experiment

`agent-service/app/agents/knowledge_agent/grounding_facts.py` compares recognized
English numeric facts before the offline candidate is allowed to run. It is kept
next to the existing grounding code but is imported only by the benchmark, not by
the live agent. No enabling flag, deployment dependency or runtime behavior was
changed. The original extractive validator is still the only runtime implementation.

The new layer compares exact decimal values, signs, recognized currencies, units,
explicit calendar dates and supported comparison boundaries. It can distinguish
`at least 18` from `older than 18` and `under 16` from `16 or younger`. It recognizes
selected equivalent forms such as thousands separators, `10%`/`10 percent`, full
English/ISO dates and working/business days. These normalization choices need
domain review before deployment. There are no handbook-specific IDs, fee amounts
or legal rules in the implementation.

Ambiguous or unsupported number formats, written quantities, non-ASCII numerals,
partial/slash dates, ranges, invalid dates and oversized inputs cause abstention.
The experiment does not silently drop or guess these facts. This is conservative
and will reject some legitimate paraphrases, including unchanged unsupported forms.
That behavior does not affect the existing runtime's exact-copy acceptance.

Matching signatures are necessary only within the experiment, not sufficient proof
of support. The helper cannot independently bind every amount to its semantic role
or prove negation, eligibility exceptions, obligations or permissions. Unit tests
explicitly demonstrate that swapped fee/deposit amounts and changed nonnumeric
conditions can share a signature. Bidirectional NLI remains a separate check, with
its known limitations. These examples must not be described as general factual
validation or automatic approval of source content.

Run from the agent-service directory using the local candidate files:

```text
python -m scripts.benchmark_grounding --model-directory <local-model-folder> --threshold 0.9 --bidirectional --critical-facts
python -m scripts.benchmark_grounding --model-directory <local-model-folder> --threshold 0.9 --bidirectional --critical-facts --fixture tests/grounding_english_holdout.json
python -m scripts.benchmark_grounding --model-directory <local-model-folder> --threshold 0.9 --bidirectional --critical-facts --fixture tests/grounding_english_critical.json
python -m pytest tests/test_grounding_facts.py tests/test_grounding_benchmark.py
```

The additional `grounding_english_critical.json` fixture has 24 synthetic cases
covering strict age boundaries, currency, full calendar dates, working days,
percentages and numeric roles/refund conditions. Twenty were written before its
first model evaluation; four value-role cases were subsequently added as further
adversarial probes. All labels remain draft. None is evidence of actual government
rules or an untouched future acceptance set.

The combined DeBERTa bidirectional candidate plus these checks observed:

| Fixture | Supported copies/rewrites accepted | Unsupported answers rejected | Unsupported answers accepted |
| --- | --- | --- | --- |
| Development (28) | 14/14 | 14/14 | 0 |
| Separate examples (24) | 12/12 | 12/12 | 0 |
| Critical-fact probes (24) | 12/12 | 12/12 | 0 |

All 76 outcomes matched the synthetic labels at the existing experimental `0.9`
cutoff. This closes the specific observed examples, not the GA-222 acceptance task.
The threshold was not calibrated on a representative corpus, and the examples have
now been seen. No claim of general accuracy, production readiness or complete
condition coverage follows from this result.

The benchmark skips per-example model inference when facts fail and returns a
null model score, rather than inventing a negative probability. It measures these
fast rejections separately from checks that still run the model. In the latest
local run, median fast rejections were approximately 0.05-0.15 ms; median
model-checked pairs were 138-205 ms, with p95 283-397 ms. Model-checked pair timings
include the fact comparison, tokenization and both NLI directions. Mixed medians
must not be presented as typical valid-answer latency because fast rejections
reduce them. Startup, long inputs, multi-claim answers, concurrency and university
deployment resource limits still need separate evaluation. No new paid calls or
external inference requests are introduced by the experiment.

Before runtime integration: independent fixture review; broader critical-fact and
qualification coverage; fresh examples from the approved document collection as
it grows; source-review/freshness ownership; a measured latency/resource budget;
and fail-closed integration tests for sync, async, streaming and saved references.
Do not enable free paraphrases or add the model to a deployment just because these
offline checks pass. GA-222 remains incomplete and grounding remains off by default.

### Longer-input and concurrency profile

Evaluation CLI file access is restricted to regular `.json` files inside this
checkout after resolving parent components and symbolic links. Hidden/private
paths are rejected. Place synthetic observations and candidate model directories
within the checkout (use an ignored local directory for model data); do not pass
private configuration files or citizen records. Profile outputs must be new JSON
files inside the checkout and are opened exclusively, so existing data cannot be
overwritten. These restrictions also apply to the retrieval evaluation reader.
The PostgreSQL check runner accepts only `govai-agent-privacy-check:ci` or
`govai-ci-agent-check:local` and never pulls the test image automatically.

`agent-service/scripts/profile_grounding.py` measures a resident local candidate
with 1, 4 or 8 claims per request and 1 or 2 concurrent requests. Synthetic pair
sizes were 93, 255 and 471 model tokens, including both source and claim. Every
claim is checked even after model rejection, to expose full validation work.
Reports separate scheduling/queue time, service time and total completion time.
Inputs are repeated fictional sentences, not an approved corpus or application
load test. Three/six samples per scenario are exploratory, not stable production
p95 estimates. One inference thread was used in the shared resident session.

Selected total medians on this computer, measured on 6 December 2026:

| Pair tokens | Claims | One request | Two concurrent requests |
| --- | --- | --- | --- |
| 93 | 1 | 0.329 s | 0.348 s |
| 93 | 8 | 2.628 s | 2.750 s |
| 255 | 1 | 0.950 s | 1.034 s |
| 255 | 8 | 7.841 s | 8.534 s |
| 471 | 1 | 2.168 s | 2.483 s |
| 471 | 8 | 17.525 s | 19.752 s |

The existing extractive validator was measured separately with copied passages,
valid synthetic review metadata and server-built citations (ten/twenty samples
per scenario). Its largest eight-passage workload had a total median of 11.1 ms
for one request and 22.5 ms with concurrency. This includes synthetic draft
construction, parsing, output checks and citation construction. These behaviors
are different: exact-copy validation does not validate a free paraphrase.

Run from agent-service with the existing optional local candidate files:

```powershell
python -m scripts.profile_grounding `
  --model-directory <local-model-folder> `
  --output <local-report.json> --repeats 3

python -m scripts.profile_grounding `
  --model-directory <local-model-folder> `
  --output <local-extractive-report.json> --repeats 10 --extractive-only

python -m pytest tests/test_grounding_profile.py
```

The reference mode loads local model context to construct comparable input sizes,
but performs no inference during its measured checks. Model loading and warmup
are excluded from request timings. Neither mode includes retrieval, generation,
database persistence, HTTP, browser work or inter-service network delay. These
are not university VM measurements or response-time guarantees. The local knowledge
splitter uses 1000 characters with 200-character overlap, not 1000 model tokens;
actual content/tokenization determines pair length. Oversized evidence must still
fail closed rather than be truncated to fit this candidate's 512-token pair limit.

Local code defaults to a 25-second overall request budget, which callers can
shorten. Deployed values were not inspected. Up to 19.8 seconds of validation
alone could consume much of that budget. No team-approved validation delay or
resource budget is known. Keep the CPU semantic candidate outside runtime and
retain the existing extractive implementation while evaluating the trade-off.

Independent review and approved-corpus evaluation are still pending. The team
must identify approved document titles/revisions and an independent reviewer.
The two earlier handbook records remain `approved_in_collection=false` in the
local retrieval fixture. A hidden-label synthetic review packet does not change
that status. Extend coverage across the rest of the intended document collection
as approved sources become available; full corpus acceptance is not established.

### Saved citation snapshots and history

`agent-service/app/conversations/citations.py` defines a bounded, versioned snapshot.
It binds citation metadata to the exact saved answer using SHA-256. Each reference
retains its source chunk ID, content-based document revision ID, passage hash,
title, page and available dates. The snapshot also records when validation happened.
It does not retain a second copy of the passage or an LLM/provider response.

`citations_ciphertext` is a nullable field on `conversation_turns`, capped at 16 KiB
before encryption. The existing AES-256-GCM key ring encrypts it with distinct
conversation/turn/field associated data. Answer, context and citation ciphertext
are saved by one transaction guarded by pending status and attempt number. A stale
attempt cannot save a new snapshot. A ciphertext copied to another conversation or
turn cannot be decrypted; a snapshot with a different answer hash cannot be used.
The runtime grants are extended only to update this field alongside its answer.

Replay and history return source numbers, titles and pages only. Private IDs,
hashes, dates and validation records are not serialized to public history. Source
titles are prefixed `Saved reference (not reverified):` to distinguish the historical
snapshot from current review. No retrieval/model call or silent live reapproval is
made during replay. Old NULL snapshots stay absent; no migration invents citations.
Unreadable or mismatched citation data is omitted while a readable answer remains
available. Current output checks still apply, and changed fallback text cannot
inherit citations from the old answer. Source records are not promoted into trusted
system instructions when conversation memory is restored.

Conversation deletion and retention already delete the containing turn, so they
remove snapshots too. The existing `scripts/reencrypt_memory.py` now selects,
reseals and counts citation ciphertext with the other encrypted fields. Keep old
keys until the updated utility reports no old-key values; an older utility does
not know about this column.

Deployment sequence (not performed on the VM):

1. Take the team's normal database backup.
2. The database owner runs the existing `python scripts/setup_memory_tables.py`
   against the intended agent database, using privately configured owner access.
   Its additive, idempotent SQL adds the nullable column and narrow runtime grant.
3. Deploy the updated agent only after setup; startup checks the new column even
   when grounding is off, because history and turn queries include it.
4. Check a new grounded answer, retry, owner history and cross-owner denial with
   the approved deployment test account. Current-source revalidation is separate.

Rollback may keep the additive column and data while restoring an older binary;
that binary will not return these references. Do not drop the column or retire
old encryption keys as a routine rollback. Backups require the corresponding key
ring to recover encrypted snapshots. No existing ciphertext is rewritten by setup.

Local acceptance uses the existing disposable-only runner:

```text
python -m pytest tests/test_citation_persistence.py
python scripts/check_privacy_postgres.py --image govai-ci-agent-check:local
```

The database runner checks a fresh marked PostgreSQL cluster on an internal local
Docker network, with no published ports or shared database URL. Its generated test
containers/network are removed afterward. Tests cover actual SQL schema/grants,
atomic answer/snapshot persistence, ownership, replay, per-turn ciphertext binding,
idempotent setup and key rotation. These local results are not VM rollout evidence.
