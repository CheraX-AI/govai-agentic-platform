# agent-service

LangGraph agents for GovAI. Clients talk only to the agents. The Orchestrator
(`app/agents/orchestrator`) validates each message, routes it to an agent, and keeps the
conversation memory. The Knowledge Agent answers questions from the government
documents in the knowledge service (RAG), through its internal retrieval API.

```text
core-service (Go) ── POST /api/v1/chat ──► app/api (FastAPI)
Client (Chainlit chat, LangGraph Studio)         │
   └─► Orchestrator graph ◄──────────────────────┘
         input_validation ─► input_safety ─► router
           ├─ knowledge ─► [context_update] ─► KnowledgeAgent
           └─ small_talk ─► SmallTalkResponder
         then response_validation ─► [summarize] ─► [remember]
         KnowledgeAgent
         ├─ search query from the context step, else the follow-up rewritten to stand alone
         ├─ KnowledgeRagClient ── POST /api/v1/retrieve ──► knowledge-service (RAG)
         ├─ RAG prompt with the numbered chunks
         └─ Masked Azure OpenAI call ─► validated answer
```

All model paths use the same external-provider privacy boundary. The optional
grounding mode retains server-built citations; the default legacy mode removes
model-written document-number markers. Model text is buffered until validation
before it is released through the streaming API.

A new agent (e.g. Application or Booking) adds a route in `orchestrator/constants.py`,
its description in `orchestrator/prompts.py`, and its node in `build_graph()`. It answers
through `answer(question, request_id=None, history=())`, like the Knowledge Agent.

## Folder structure

```text
agent-service/
├── app/
│   ├── api/
│   │   ├── main.py                 # create_app(): POST /api/v1/chat and GET /health; builds memory
│   │   ├── conversations.py        # History routes: list, turns, delete one, delete all
│   │   ├── schemas.py              # Chat and history models: the core-service contract
│   │   ├── responses.py            # Fixed error responses and request IDs
│   │   ├── auth.py                 # Service token check (constant time), X-GovAI-Citizen, and the optional citizen ticket
│   │   └── config.py               # AGENT_API_AUTH_MODE and AGENT_API_TOKEN read from .env
│   ├── background_loop.py          # An asyncio loop in a background thread (checkpointer and MCP tools)
│   ├── intent/
│   │   ├── models.py               # IntentDecision: chat, clarify or service_request, and the checks on its reply
│   │   └── router.py               # IntentRouter: one small LLM call per message for the intent, and the reply for chat or clarify
│   ├── context/
│   │   ├── models.py               # ConversationContext, ContextUpdate, merge rules (topic changes, corrections)
│   │   ├── extractor.py            # ContextExtractor: one small LLM call per message for the context update and the search query
│   │   └── summarizer.py           # Summarizer: folds older turns into the conversation summary, five at a time
│   ├── conversations/
│   │   ├── models.py               # Conversation, turn and start types; not-found and busy errors
│   │   ├── rules.py                # Turn rules: busy, reopen, replay, title
│   │   ├── service.py              # ConversationService: start/finish turns, keep memory in step, history, delete
│   │   └── store.py                # ConversationStore: PostgreSQL (long-term memory)
│   ├── memory/
│   │   ├── config.py               # AGENT_MEMORY_* settings read from .env (memory off when the URL is blank)
│   │   ├── checkpointer.py         # open_checkpointer(): LangGraph AsyncPostgresSaver (short-term memory)
│   │   ├── encryption.py           # Key ring: AES-256-GCM with key IDs, for turns and checkpoints
│   │   ├── errors.py               # MemoryUnavailableError, MemoryDataError
│   │   └── window.py               # Which turns are kept: last N answered, no failures or repeats; the next batch to summarize; recent history for prompts
│   ├── agents/
│   │   ├── orchestrator/           # The Orchestrator: validation, routing, memory
│   │   │   ├── constants.py        # Node names, routes, citizen replies, and failure codes
│   │   │   ├── state.py            # AgentState: the conversation state every node shares
│   │   │   ├── nodes.py            # InputValidationNode, AgentNode (runs any agent), KnowledgeAgentNode, RememberNode
│   │   │   ├── memory_nodes.py     # IntentNode, ContextUpdateNode, SummarizeNode
│   │   │   ├── application_node.py # ApplicationAgentNode: one application turn with tools from the run's citizen ticket
│   │   │   ├── router.py           # Router: picks the agent for each message (falls back to knowledge)
│   │   │   ├── small_talk.py       # SmallTalkResponder: greetings, questions about GovAI, redirects
│   │   │   ├── prompts.py          # Router and small-talk prompts
│   │   │   └── workflow.py         # build_graph(), create_agents(), create_graph()
│   │   ├── validation.py           # clean_question: question limits and citizen replies (shared)
│   │   ├── knowledge_agent/
│   │       ├── agent.py            # KnowledgeAgent: rewrite, retrieve, prompt, LLM, remove [n] markers
│   │       ├── rewrite.py          # Rewrites a follow-up into a standalone search query
│   │       ├── schemas.py          # KnowledgeSource, ServiceScope, KnowledgeAnswer
│   │       ├── prompts.py          # Builds the chat messages from SYSTEM_PROMPT, the documents and the chat; LangSmith run config
│   │       └── answer_prompt.py    # SYSTEM_PROMPT for the answer step: grounded answers from the knowledge base only
│   │   └── application_agent/      # Wired behind APPLICATION_AGENT_ENABLED (off by default)
│   │       ├── agent.py            # ApplicationAgent: one turn from service choice to a saved draft
│   │       ├── schemas.py          # Tool data, ApplicationFlow, ApplicationTurn
│   │       ├── ports.py            # ApplicationTools port and tool errors
│   │       ├── mapping.py          # Maps a form onto the confirmed profile, no model call
│   │       ├── answers.py          # Reads the citizen's answer: code parsers first, then one small model call
│   │       ├── selection.py        # Picks the service the citizen asks for
│   │       ├── prompts.py          # Service and answer prompts, messages, JSON reply reader
│   │       └── replies.py          # Fixed replies that never repeat a value
│   ├── tools/
│   │   ├── knowledge_rag_client.py # KnowledgeRagClient for the knowledge-service retrieval API
│   │   ├── citizen_ticket.py       # CitizenTicket: holds the ticket so it is never copied into logs or checkpoints
│   │   ├── mcp_config.py           # MCP tool service settings (APPLICATION_AGENT_ENABLED, MCP_TOOL_*)
│   │   ├── mcp_shapes.py           # MCP tool results into the agent's models, and drafts into tool arguments
│   │   └── mcp_application_tools.py # McpToolsFactory and McpApplicationTools: the agent's tools over MCP
│   └── llm/
│       ├── config.py               # Azure OpenAI chat model settings read from .env
│       ├── exceptions.py           # LLM errors and safe error summaries
│       ├── provider.py             # LLMProvider: create the Azure OpenAI client, invoke it, classify errors
│       └── tracing.py              # LangSmith run config for any agent's LLM call
├── scripts/
│   ├── chat_ui.py                  # Chainlit chat with the agent graph
│   ├── check_llm.py                # Sends one synthetic question to the configured model
│   ├── create_memory_database.sql  # One-time: memory database and its two logins
│   ├── memory_tables.sql           # Conversation tables, status trigger, runtime grants (also on checkpoints)
│   ├── setup_memory_tables.py      # Creates the checkpoint tables, then applies memory_tables.sql (owner login)
│   └── reencrypt_memory.py         # Key rotation: re-seal values still on an old key
├── tests/                          # Unit tests, and live tests skipped without the services
├── Dockerfile                      # Image for the Chainlit chat, LangGraph Studio and the chat API
├── .dockerignore                   # Keeps .env, .venv, tests, and caches out of the image
├── .env.example                    # Template for .env (Azure OpenAI LLM, knowledge service, agent API, LangSmith)
├── langgraph.json                  # LangGraph Studio: the govai_agent graph from create_graph()
├── pytest.ini
└── requirements.txt
```

## Installation

Python 3.10 or newer. From the repository root:

```powershell
cd ai-platform/services/agent-service
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

On macOS or Linux, use `source .venv/bin/activate`.

## LLM settings

The agents use a chat model deployed in Azure OpenAI (Azure AI Foundry), through the
resource's OpenAI-compatible v1 endpoint. All LLM settings, including the API key, live
in `agent-service/.env`. The code has no default values, so each variable below is
required. (The knowledge service makes its embeddings with the same Azure OpenAI
resource, configured in `knowledge-service/rag/.env`.)

1. Copy the template: `Copy-Item .env.example .env`
2. In the Azure portal, open the resource's **Keys and Endpoint** page. Set
   `AZURE_OPENAI_ENDPOINT` to the endpoint followed by `/openai/v1`,
   `AZURE_OPENAI_API_KEY` to one of the keys, and `LLM_MODEL` to the deployment name.

| Variable | Example | Purpose |
| --- | --- | --- |
| `AZURE_OPENAI_ENDPOINT` | `https://<resource>.services.ai.azure.com/openai/v1` | The v1 endpoint; must be `https` and end with `/openai/v1` |
| `AZURE_OPENAI_API_KEY` | | Secret API key of the Azure resource |
| `LLM_MODEL` | `gpt-4.1-mini-1` | The Azure **deployment name** the agents use |
| `LLM_TEMPERATURE` | `0.1` | Sampling temperature, 0–1; low values keep answers close to the documents |
| `LLM_MAX_TOKENS` | `1024` | Maximum tokens in one answer, 1–4096 |
| `LLM_TIMEOUT_SECONDS` | `30` | Seconds to wait for Azure OpenAI, up to 120 (one retry on a dropped connection, 429, or 5xx) |

### How the settings are loaded

- `load_llm_settings()` reads `agent-service/.env` directly.
- Real environment variables override values in `.env`, which is useful in CI.
- A missing, blank, or invalid value stops with a message that names the variable,
  for example `LLM_MODEL is required in .env` or
  `LLM_TEMPERATURE: Input should be less than or equal to 1`.
- agent-service has its own `.env`; it does not read the knowledge-service `rag/.env`.

### Keeping the key secret

- `.env` is ignored by Git. Never commit it, and never put the key in code, logs, or chat.
- The key is a Pydantic `SecretStr`, so it is hidden when settings are printed, and
  error messages never include it.
- The OpenAI client treats the key as a secret field, so it is never part of a LangSmith
  trace (checked in `tests/test_llm_provider.py`).
- Requests go only to `AZURE_OPENAI_ENDPOINT`, over HTTPS.

### Check the settings

```powershell
python scripts/check_llm.py
```

The script sends one synthetic question with one synthetic document (no real
government information) and prints the endpoint, the deployment, the prompt version, whether the call
was traced to LangSmith, and the answer.

Exit codes: `0` the model answered, `1` the call failed, `2` invalid settings.

### Use in code

```python
from app.agents.knowledge_agent.prompts import build_rag_messages, build_trace_config
from app.llm.provider import invoke_llm, load_llm_provider

# Create once at startup and pass it to the agents
provider = load_llm_provider()

# sources: retrieval results (dicts or KnowledgeSource), best match first
messages = build_rag_messages(question, sources)
answer = invoke_llm(provider, messages, config=build_trace_config())
```

Creating the provider makes no API call, so a wrong key or deployment name shows up on
the first question.

| Error | Meaning |
| --- | --- |
| `LLMConfigError` | A setting is missing or invalid, or the client could not be created |
| `LLMAuthError` | Azure OpenAI rejected the API key (401, 403) |
| `LLMTimeoutError` | Azure OpenAI did not answer within `LLM_TIMEOUT_SECONDS` (or 408, 504) |
| `LLMUnavailableError` | Azure OpenAI is not reachable, rate limiting (429), or had a server error (5xx) |
| `LLMRequestError` | Azure OpenAI rejected the request: unknown deployment (404), the content filter blocked the question or answer, or e.g. a prompt that is too long |
| `LLMError` | Base class; also an empty answer or an unexpected failure |

Error messages keep only the HTTP status and Azure's error code (e.g. `DeploymentNotFound`),
never the error body, because it can repeat the request, which holds the citizen's question.

## Knowledge Agent and RAG

The Knowledge Agent answers only from the published documents stored in the knowledge
service: whatever PDFs have been uploaded and processed there. It never uses other
information. Adding a document to the knowledge service makes it available to the agent
without any change here.

For each question, `KnowledgeAgent.answer()`:

1. asks the knowledge service for the best-matching chunks (`KNOWLEDGE_TOP_K`), searching
   every published document with the standalone query (see Conversation context);
2. builds the messages (`SYSTEM_PROMPT` plus the numbered chunks, or a line saying the
   knowledge base has no information, then the earlier chat and the question) and calls
   the Azure OpenAI model; only `SYSTEM_PROMPT` tells the model how to answer;
3. removes any `[n]` document numbers the model still wrote (an answer of only numbers
   is an `LLMError`);
4. returns a `KnowledgeAnswer`: the answer, the scope, and the prompt version. Citizens
   are never shown which documents the answer came from.

### Knowledge service settings

Add these to `agent-service/.env` (all required, no defaults):

| Variable | Example | Purpose |
| --- | --- | --- |
| `KNOWLEDGE_SERVICE_URL` | `http://127.0.0.1:8020` | Address of the knowledge service retrieval API |
| `KNOWLEDGE_TOP_K` | `5` | Chunks retrieved for each question, 1–50 |
| `KNOWLEDGE_TIMEOUT_SECONDS` | `30` | Seconds to wait for the knowledge service, up to 120 |

### Run it

1. Start ChromaDB and the knowledge service retrieval API, see
   [knowledge-service/rag/README.md](../knowledge-service/rag/README.md#retrieval-api-internal):

   ```powershell
   cd ai-platform/services/knowledge-service/rag
   .venv\Scripts\Activate.ps1
   uvicorn app.api.main:app --host 127.0.0.1 --port 8020
   ```

2. Chat with the agent from the `agent-service` folder, in either:

   - **LangGraph Studio:** `langgraph dev`, then send a message to the `govai_agent` graph.
   - **Chainlit chat:** `chainlit run scripts/chat_ui.py --port 8502`, then open
     http://127.0.0.1:8502.

   Or run everything in Docker, see [Run with Docker](#run-with-docker).

Every question is one LangSmith trace: the graph run, the `router_route` call, then
either `small_talk_answer`, or `knowledge_agent_rewrite` (follow-ups without a context query only),
the `knowledge_rag_retrieve` retriever step (the chunks used), and the
`knowledge_agent_answer` Azure OpenAI call.

### Use in code

```python
from app.agents.orchestrator.workflow import create_graph
from langchain_core.messages import HumanMessage

graph = create_graph()
result = graph.invoke(
    {"messages": [HumanMessage(content=question)]},
    {"run_name": "govai_chat", "metadata": {"request_id": request_id}},
)
reply = result["messages"][-1].content          # the answer text
answer = result["knowledge_answer"]            # answer, scope, prompt_version (None on failure or small talk)
route = result["route"]                         # "knowledge" or "small_talk" (None when the message was invalid)
```

### Errors

The graph never shows internal errors. The details are logged with the request ID:

| Situation | Reply |
| --- | --- |
| Greeting, thanks, a question about GovAI, or an unrelated request | The router sends it to small talk: a short reply, no documents |
| Documents found | The answer, without naming the documents |
| A government service the documents do not cover | The Knowledge Agent says GovAI has no official information on it yet and points to the relevant authority; it never answers from its own knowledge |
| No matching documents | The Knowledge Agent says it could not find the information, following `SYSTEM_PROMPT` |
| Router fails or replies with an unknown route | The message goes to the Knowledge Agent |
| Query rewrite fails | The citizen's own words are searched |
| Small-talk model call fails | The same "temporarily unavailable" message as below |
| Knowledge service down or timed out (`KnowledgeServiceUnavailableError`) | "The GovAI assistant is temporarily unavailable. Please try again in a few moments." |
| Azure OpenAI failed (`LLMError` subclasses) | The same message |
| Empty or too long question | A reply that says how to ask (no router, agent or knowledge service call) |
| A message under 3 characters, e.g. "hi" or "ok" | Not searched; the model answers it without documents |
| Missing setting | `create_graph()` stops with a message naming the variable |

| Client error | Meaning |
| --- | --- |
| `KnowledgeServiceConfigError` | A `KNOWLEDGE_*` setting is missing or invalid |
| `KnowledgeServiceUnavailableError` | Not reachable, timed out, or the search failed (5xx) |
| `KnowledgeServiceRequestError` | The knowledge service rejected the request (4xx) |
| `KnowledgeServiceError` | Base class; also an invalid response |

## Chat API for core-service

`app/api` is the internal HTTP API that core-service (Go) calls for the citizen chat
(the "FastAPI AI API" box in the GovAI block diagram). Citizens never call it directly:
core-service checks their Keycloak login, verified email and `citizen` role first, then
forwards only the question text.

```text
Citizen app ─► core-service POST /api/chat/message (JWT, citizen)
                 └─► agent-api POST /api/v1/chat (service token, X-Request-ID)
                       └─► graph ─► Knowledge Agent ─► knowledge-service + Azure OpenAI
```

The API runs the graph, not the Knowledge Agent, so a Coordinator Agent can be added
inside the graph later without changing the contract.

### Contract

The same contract is enforced in `backend/pkg/chatcontract`, which rejects unknown
fields; change both sides together.

```http
POST /api/v1/chat
Authorization: Bearer <AGENT_API_TOKEN>
X-GovAI-Citizen: <Keycloak subject core-service verified>
X-Request-ID: <optional, [A-Za-z0-9-]{1,64}>
Content-Type: application/json

{"message": "What documents do I need for a passport?", "conversation_id": "3f2b8c1e-9a4d-4f6b-8c2e-1d7a5b9e0f34"}
```

```json
{"answer": "Bring form TF-1.", "conversation_id": "3f2b8c1e-9a4d-4f6b-8c2e-1d7a5b9e0f34"}
```

`conversation_id` is optional (a lowercase UUID). Without it the agent creates a new
conversation for the citizen and returns its ID; with it the agent checks that the
conversation belongs to that citizen (see "Conversations and memory"). With memory off,
no ID is returned, and a request that names one gets 404 so the app starts a new chat.

`message_id` is optional too (a lowercase UUID). The web and mobile apps create the
conversation ID themselves and a message ID for each question, and resend both on every
retry of it:

- an unknown `conversation_id` sent with a `message_id` is created for the citizen
  (another citizen's ID is still 404);
- a retry of an answered message gets the saved answer, at any age, with no model call;
- a retry while it is still being answered gets 409; a failed one is answered again
  in the same turn, or, when a later question was asked after it, as a new turn at the
  end, so memory keeps the order the questions were asked.

So a first message that timed out never makes a second conversation or a second run.

### Request deadline

Every chat request has a deadline: `AGENT_REQUEST_DEADLINE_SECONDS` (default 25), or less
when core-service sends `X-GovAI-Budget-Ms` (the time it will still wait, minus 1.5s).

| Step | Rule |
| --- | --- |
| Context update | At most 4s, no retry; skipped when less than 18s are left (the old context is kept) |
| Document search | Never past the time the answer needs (6s) plus 2s for saving |
| Answer | Its own timeout, cut to the time left minus 2s; a 429, 5xx or dropped connection is retried once only if 6s are left; a timeout is never retried |
| Summary | When 5s are left (2s save + 3s call); its timeout is the time left minus 2s, at most 8s; otherwise a later turn makes it |
| Save | Always: an answer that finished after core-service stopped waiting is saved, so the retry gets it |

The LLM client itself never retries. Each finished request logs `total_ms` and the
`steps_ms` of start, restore, context, search, answer, summary and save, never any text.
`python scripts/measure_latency.py` reports p50, p95 and p99 against a simulated search
and LLM (no service or token is used); `--slow-share` makes a share of LLM calls hang.

The reply has no `sources`: the answer comes from the retrieved documents, but citizens
are not shown which ones. core-service still sends the apps `"sources": []`.

| Situation | Status | Body |
| --- | --- | --- |
| Answer, or "not in the documents" | 200 | `{"answer": "...", "conversation_id": "..."}` |
| Empty question, or one the search refuses | 200 | advice on how to ask, as the answer |
| Conversation unknown or another citizen's | 404 | `{"detail": "Conversation not found."}` |
| A question of this conversation is still being answered | 409 | `{"detail": "..."}`, `Retry-After: 2`; core-service sends the apps 503 `answer_pending`, and they ask again |
| Knowledge service, Azure OpenAI or the conversation database failed | 503 | `{"detail": "..."}` |
| Missing or wrong token, or missing or invalid `X-GovAI-Citizen` (checked before the body) | 401 | `{"detail": "..."}` |
| Body is not exactly `{"message": "<1-1000 characters>"}` plus an optional valid `conversation_id` and `message_id` | 422 | fixed message; the input is never echoed |

History routes (same two headers; 404 for another citizen's conversation, 503 when memory is off):

| Route | Result |
| --- | --- |
| `GET /api/v1/conversations?offset=0&limit=20` | `{"conversations": [{"id", "title", "created_at", "last_turn_at"}], "next_offset"}`, newest first; only conversations with at least one answered turn |
| `GET /api/v1/conversations/{id}/turns?before=<seq>&limit=20` | `{"turns": [{"seq", "question", "answer", "created_at", "answered_at"}], "next_before"}`, oldest first |
| `DELETE /api/v1/conversations/{id}` | 204; removes the turns and the checkpoint (503 if either fails: retry) |
| `DELETE /api/v1/conversations` | 204; every conversation of the citizen |

`GET /health` needs no token. There are no `/docs` or OpenAPI pages. Logs hold the
request ID and outcome, never the question, answer, token or citizen.

### Settings

| Variable | Value |
| --- | --- |
| `AGENT_API_AUTH_MODE` | `bearer` (normal) or `none` (local test only: only callers on this machine are accepted, so it never works from Docker) |
| `AGENT_API_TOKEN` | 32+ printable ASCII characters; the same value as core-service's `KNOWLEDGE_AGENT_BEARER_TOKEN` |
| `AGENT_REQUEST_DEADLINE_SECONDS` | 5-30, default 25: keep it below core-service's `KNOWLEDGE_AGENT_TIMEOUT` |
| `LANGSMITH_ALLOW_CONTENT` | `true` only for synthetic test questions: the API refuses to start with tracing on unless both `LANGSMITH_HIDE_*` are `true` or this is set |
| `AGENT_MEMORY_*` | Conversations and memory, see "Conversations and memory" |

Make a token with `python -c "import secrets; print(secrets.token_urlsafe(48))"`.
Startup stops with an error if the mode or token is invalid.

### Run it and connect core-service

core-service sends its token only over HTTPS. The `agent-api` compose service serves
HTTPS with the local development certificate (`infrastructure/keycloak/tls/api-cert.pem`,
see `infrastructure/keycloak/HTTPS-SETUP.md`) on `127.0.0.1:8030`:

```powershell
docker compose up -d --build knowledge-service agent-api
```

Then in `backend/services/core-service/.env`:

```dotenv
KNOWLEDGE_AGENT_URL=https://127.0.0.1:8030/api/v1/chat
KNOWLEDGE_AGENT_AUTH_MODE=bearer
KNOWLEDGE_AGENT_BEARER_TOKEN=<same value as AGENT_API_TOKEN>
KNOWLEDGE_AGENT_CA_FILE=../../../infrastructure/keycloak/tls/ca.pem
```

Without Docker, from this folder (core-service calls the agent over HTTPS only):

```powershell
uvicorn app.api.main:app --host 127.0.0.1 --port 8030 --env-file .env `
  --ssl-certfile ../../../infrastructure/keycloak/tls/api-cert.pem `
  --ssl-keyfile ../../../infrastructure/keycloak/tls/api-key.pem
```

On Linux the container user (uid 10001) must be able to read the mounted `api-key.pem`.

## Conversations and memory

agent-service owns every conversation. It creates the conversation IDs, records which
citizen owns each one, keeps every question and answer, and serves the history.
core-service keeps no conversation data: it verifies the citizen's login and sends the
agent the citizen's Keycloak subject next to the service token.

```text
core-service ─(service token, X-GovAI-Citizen, {message, conversation_id?})─► agent-api
  1. start the turn in PostgreSQL     new conversation, or check the owner (404 if not theirs)
                                      same question pending → 409; repeat within 10 min → stored answer
  2. short-term memory (checkpoint)   missing or out of date → context and summary, and the answered turns after it, from conversation_turns
  3. graph                            update the context → knowledge-service (searching with the standalone query) + Azure OpenAI → summarize older turns → trim → save checkpoint
  4. finish the turn in PostgreSQL    answer and context saved before it is returned; failed turns are marked failed;
                                      older checkpoints of the conversation are pruned
```

Both stores are tables in the PostgreSQL database `govai_agent`.

| Tables | Role | What they hold |
| --- | --- | --- |
| `conversations`, `conversation_turns` | Long-term memory, the source of truth | Owner and encrypted title; every question and answer, and the context (with the summary of older turns) after each answer, encrypted, with status |
| `checkpoints`, `checkpoint_blobs`, `checkpoint_writes` | Short-term memory (LangGraph `AsyncPostgresSaver`, `thread_id` = conversation ID) | One checkpoint per conversation, tagged with the turn it answered: the last `AGENT_MEMORY_MAX_TURNS` answered turns, the last reply and answer, all encrypted |

- **Turn rules** (moved from core-service): a question is saved as pending before the
  model runs, and no answer is returned before it is saved. The same question asked while
  pending gets 409. A failed question is retried in the same turn. A repeat within
  `AGENT_MEMORY_REPLAY_SECONDS` of its answer gets the stored answer without a model call.
- **What short-term memory keeps.** Only answered turns, greetings and thanks included. Invalid
  questions get their advice as the answer, but the turn is marked failed and is neither
  remembered nor shown in history. A conversation whose first question failed is not listed
  until a question in it is answered, so no empty conversations appear.
- **Follow-ups.** Every remembered turn is sent to the model as chat messages, so it can follow
  up on them. The knowledge service is searched with the message rewritten to stand alone
  (see Conversation context).
- **Summary of older turns.** Once 5 answered turns are beyond `AGENT_MEMORY_MAX_TURNS`, one small
  LLM call folds the 5 oldest turns the summary does not cover yet into a running summary (intent,
  decisions, progress, open questions; no personal details, emails and long digit runs are removed)
  of at most `AGENT_MEMORY_SUMMARY_MAX_TOKENS`, and those still in memory leave it in the same step.
  The batch is read from `conversation_turns` (the answered turns after the last one the summary
  covers), never a turn the window still shows. Until then the older turns stay in memory and in
  the prompt. The summary and the last turn it covers are part of the context, so they are saved
  encrypted with each completed turn, in the same transaction as the answer: the summary advances
  only when the answer is saved. A rebuilt checkpoint gets the summary and only the turns after
  that turn, so no turn is summarized twice. The summary call has its own client: the token limit,
  an 8-second timeout and no retry, as the citizen waits for it. An empty, placeholder or too short
  reply counts as failed. A failed summary changes nothing and the next answered turn tries again;
  after 10 turns waiting, the oldest leave short-term memory but stay in PostgreSQL, so memory stays
  bounded and no turn is lost: later turns summarize them, one batch per turn. The Knowledge Agent
  gets the summary in its system message, as data. A new topic keeps the summary.
- **Future work.** Summarizing asynchronously, after the reply, so the citizen never waits for it.
- **Intent (optional).** When `build_graph()` gets an `intent_router`, every valid message first goes to the intent node, before the router (the API does not pass one: the router and small talk answer chat): one small LLM call with the same
  `LLM_MODEL`, its own client (150 output tokens, a 3-second timeout, no retry) and a compact
  prompt (version `intent-v1`). It gets the context's service and intent, the previous question
  and the last 300 characters of the previous reply (emails and long digit runs removed), and the
  newest message. `chat` (greetings, thanks, "who are you") gets a short natural reply and
  `clarify` (it cannot tell what the citizen wants) gets one clarifying question; both skip the
  context call, the search and the answer call, and are saved as answered turns, with the context
  left as it was. `service_request`, including follow-ups, goes on to the router unchanged.
  The node never states service facts: a reply over 400 characters or holding a number or a link
  is rejected, and the message goes to the workflow instead, whose answers come from the documents.
  A failed or invalid call, less than 12 seconds left, or an empty or too long message also goes
  to the router. Logs and traces get only the intent label. Without memory the node still runs.
- **Conversation context.** Before each answer a small LLM call (only the previous context, the
  citizen's previous question (at most 200 characters, emails and long digit runs removed) and the
  newest message, never the chat) updates the active service, the intent and up to 6 task details;
  the Knowledge Agent gets them in its system message. Another service drops the earlier details, a
  correction replaces a value, and a new topic starts empty. Greetings and invalid messages make no
  call, and a failed call keeps the previous context. Details that look personal (names, ID or phone
  numbers, emails, addresses, dates of birth) are dropped. The context is saved encrypted with each
  completed turn and restored with the turns when the checkpoint is rebuilt, so it outlives the
  turn window.
- **Search query.** The same call also returns `search_query`: the newest message rewritten as a
  standalone search (after "How do I renew my passport?", "How much does it cost?" becomes
  "passport renewal fee"). It is cleaned the same way, capped at 200 characters, used for this run
  only, and never stored or logged; in the checkpoint it is a message, so it is encrypted and
  cleared before saving. Without one (a failed or skipped call, or memory off) the search uses
  "<service>: <question>" when a service is active, else the question as typed. The model always
  gets the question as typed.
- **Memory is never ahead of the turns.** Each checkpoint is tagged with the turn its run
  answered and the answered turn it started from; it is used only when those are the
  conversation's newest two answered turns. One left by a failed run, by an answer that could
  not be saved, by two questions answered at the same time, or that cannot be decrypted is
  deleted and rebuilt from `conversation_turns`. No state is kept in the process, so any
  number of uvicorn workers can serve one conversation.
- **PostgreSQL is required.** The API does not start if the database is unreachable or the
  tables are not set up. A database error during a request gives 503 and marks the turn
  failed, so a retry reopens it. Both pools check a connection before use, so the API
  recovers by itself after a database restart.
- **Encryption.** Questions, answers, contexts, titles and every checkpoint value (messages, reply,
  answer, pending writes) are AES-256-GCM encrypted with the agent key ring. Turn values are
  also bound to their conversation, turn and field, so a moved value cannot be decrypted;
  checkpoint values are not (LangGraph's serializer has no place for it). Readable in the
  checkpoint tables: the conversation ID, version strings, the failure code, and the
  `request_id`, `conversation_id`, `turn_id` and `after_turn_id` metadata. Turns that cannot
  be decrypted are left out (and counted in a warning).
- **Trust (accepted risk).** The agent trusts `X-GovAI-Citizen` because only core-service
  holds the service token. Anyone with the service token could act as any citizen, so keep
  it only in the two `.env` files and replace it if it is ever exposed.
- **No memory.** With `AGENT_MEMORY_DATABASE_URL` blank the API answers every question alone,
  stores nothing and returns no conversation ID. The Chainlit chat and LangGraph Studio never
  use this memory.

### Memory settings

| Variable | Value |
| --- | --- |
| `AGENT_MEMORY_DATABASE_URL` | Runtime login `govai_agent_app` for `govai_agent`; blank turns memory off. Host `postgres` from the agent-api container, `127.0.0.1` from a local uvicorn |
| `AGENT_MEMORY_DATA_KEY` | Secret, base64 of 32 random bytes; back it up apart from the database |
| `AGENT_MEMORY_DATA_KEY_ID` | 1-255, default 1: the ID stored with every value the key seals |
| `AGENT_MEMORY_OLD_DATA_KEYS` | Secret, `id:base64,...`: older keys that can still decrypt |
| `AGENT_MEMORY_MAX_TURNS` | 1-20, default 15: answered turns kept in short-term memory; older ones are summarized five at a time |
| `AGENT_MEMORY_IN_FLIGHT_SECONDS` | 40-600, default 45: a pending question older than this was abandoned; always longer than any request deadline |
| `AGENT_MEMORY_REPLAY_SECONDS` | 0-3600, default 600 |
| `AGENT_MEMORY_SUMMARY_MAX_TOKENS` | 100-700, default 300: longest summary of the turns older than the window |
| `AGENT_MEMORY_POOL_MIN_SIZE` | 1-20, default 1: connections each of the two pools keeps open |
| `AGENT_MEMORY_POOL_MAX_SIZE` | 1-50, default 4: most connections each pool opens; not below the minimum |
| `AGENT_MEMORY_POOL_TIMEOUT_SECONDS` | 1-30, default 5: seconds to wait for a free connection |
| `APPLICATION_AGENT_ENABLED` | `true` or `false`, default `false`: see "Application Agent and MCP" |
| `MCP_TOOL_URL` | Required when enabled: `https://...`, or `http://` for loopback or a host in `MCP_TOOL_INTERNAL_HOSTS`; no credentials or query |
| `MCP_TOOL_TOKEN` | Secret, required when enabled: bearer token of the MCP tool service, 32-8192 printable characters |
| `MCP_TOOL_TIMEOUT_SECONDS` | Above 0 and at most 30, default 10: one tool call |
| `MCP_TOOL_INTERNAL_HOSTS` | Lowercase host names allowed over plain http, comma separated |

Pool sizing: `replicas x uvicorn workers x 2 pools x AGENT_MEMORY_POOL_MAX_SIZE` must not exceed
the share of PostgreSQL `max_connections` that the `govai_agent` login may use.

### Application Agent and MCP

The Application Agent prepares an application draft from the citizen's confirmed profile and
documents. It is off by default (`APPLICATION_AGENT_ENABLED=false`). When it is on:

- It needs memory (`AGENT_MEMORY_DATABASE_URL`): an application spans turns. With memory off, startup
  logs a warning and the agent stays off.
- Its tools run on the MCP tool service (`MCP_TOOL_URL`), one MCP session per call, with the bearer
  token `MCP_TOOL_TOKEN`.
- core-service sends the citizen ticket in `X-GovAI-Citizen-Ticket`. The agent passes it on to the
  MCP tool service and never decodes, stores or logs it; it is kept in a `CitizenTicket` object so
  LangGraph does not copy it into checkpoint or trace metadata.
- Keep it off until the citizen tools exist on the MCP tool service (plan Phase F) and the
  department form fields carry a label and source (plan C5); until then every form read is rejected.

### One-time setup

On the shared PostgreSQL server (the root compose `postgres` service), from this folder,
with new random passwords:

```powershell
# 1. Database and logins (as a PostgreSQL superuser)
psql -U postgres -h 127.0.0.1 -p <port> -v owner_password='<random>' -v app_password='<random>' -f scripts/create_memory_database.sql

# 2. Tables and runtime grants (as the owner; the URL is read from the environment only)
$env:AGENT_MEMORY_OWNER_DATABASE_URL = "postgres://govai_agent_owner:<owner password>@127.0.0.1:<port>/govai_agent?sslmode=disable"
python scripts/setup_memory_tables.py
Remove-Item Env:AGENT_MEMORY_OWNER_DATABASE_URL

# 3. In .env (host postgres for the agent-api container, 127.0.0.1 for a local uvicorn)
#    AGENT_MEMORY_DATABASE_URL=postgres://govai_agent_app:<app password>@postgres:5432/govai_agent?sslmode=disable
#    AGENT_MEMORY_DATA_KEY=<base64 of 32 random bytes>
```

`setup_memory_tables.py` runs LangGraph's checkpoint migrations, then applies
`scripts/memory_tables.sql`; it is safe to run again. Run it again after upgrading
`langgraph-checkpoint-postgres`: the runtime login cannot migrate, so the API does not start
on an older checkpoint schema. Also run it again after upgrading agent-service when
`memory_tables.sql` changed (for example the `context_ciphertext`, `application_ciphertext`, `attempt` and `client_message_id` columns): the API checks for them
and does not start without them.

### Rotating the key

1. Generate a new key. In `.env` set it as `AGENT_MEMORY_DATA_KEY` with a new
   `AGENT_MEMORY_DATA_KEY_ID`, and move the old one to `AGENT_MEMORY_OLD_DATA_KEYS` (`1:<old key>`).
2. Restart agent-api: new values use the new key, old ones still read.
3. Run `python scripts/reencrypt_memory.py` with `AGENT_MEMORY_OWNER_DATABASE_URL` set, until it
   reports 0 values left; then remove the old key from `.env` and restart.

The script also deletes checkpoints still sealed with an old key; the next question of those
conversations rebuilds them from `conversation_turns`.

To clear short-term memory (for example after a test), delete the conversation's rows from
`checkpoints`, `checkpoint_blobs` and `checkpoint_writes` (`thread_id` = conversation ID); the
next question restores from `conversation_turns`.

## Run with Docker

`ai-platform/docker-compose.ai.yml` runs the knowledge service and the agent together
with the root `docker-compose.yml` (ChromaDB, SeaweedFS, and the `govai-network`).

```text
Browser ──► agent-chat (Chainlit, 127.0.0.1:8502) ──► knowledge-service (no published port)
Browser ──► agent-studio (LangGraph dev, 127.0.0.1:2024, optional)   └─► chromadb
core-service ──► agent-api (HTTPS chat API, 127.0.0.1:8030) ──► knowledge-service
```

| Service | Image | Port on your machine | Purpose |
| --- | --- | --- | --- |
| `knowledge-service` | `govai-knowledge-service` | none | Internal retrieval API; only the agent can reach it |
| `agent-chat` | `govai-agent-service` | `127.0.0.1:8502` (`AGENT_CHAT_PORT`) | Chainlit chat with the Knowledge Agent |
| `agent-studio` | `govai-agent-service` | `127.0.0.1:2024` (`AGENT_STUDIO_PORT`) | LangGraph Studio; only with `--profile studio` |
| `agent-api` | `govai-agent-service` | `127.0.0.1:8030` (`AGENT_API_PORT`) | HTTPS chat API for core-service (see "Chat API for core-service") |

### Before the first run

1. The root `.env` exists (see the repository README), as for ChromaDB and SeaweedFS.
2. `agent-service/.env` and `knowledge-service/rag/.env` exist with their settings. Compose
   reads them at runtime; they are never copied into the images. The Docker addresses are
   set by compose and replace the `localhost` values in those files:
   `KNOWLEDGE_SERVICE_URL=http://knowledge-service:8020`, `CHROMA_HOST=chromadb`,
   `CHROMA_PORT=8000`, and `OBJECT_STORAGE_ENDPOINT=http://seaweedfs:8333`.
3. Documents are uploaded and processed (see the knowledge-service README).

### Commands

All commands are in [ai-platform/README.md](../../README.md). In short, from the
repository root:

```powershell
$env:COMPOSE_FILE = "docker-compose.yml;ai-platform/docker-compose.ai.yml"   # once per terminal

docker compose up -d --build knowledge-service agent-chat     # start the chat
docker compose --profile studio up -d agent-studio            # also start LangGraph Studio
docker compose up -d --build knowledge-service agent-api      # chat API for core-service
docker compose logs -f agent-chat knowledge-service           # logs
docker compose stop agent-chat agent-studio knowledge-service # stop
```

Then open http://127.0.0.1:8502 for the chat, or LangGraph Studio at
`https://smith.langchain.com/studio/?baseUrl=http://127.0.0.1:2024`.

- Stop a local `chainlit run` on port 8502 first, or set `AGENT_CHAT_PORT` to another port.
- `agent-chat` starts only after `knowledge-service` passes its `/health` check.
- Both images run as a non-root user and contain no `.env`, tests, or virtual environment.
- After a code change, run the `up -d --build` command again.

## Prompt templates

Each agent keeps its own prompts. The Orchestrator's router and small-talk prompts
(GovAI persona, greetings, off-topic redirects) are in `app/agents/orchestrator/prompts.py`.
The Knowledge Agent prompts are in `app/agents/knowledge_agent/`:

| Name | Purpose |
| --- | --- |
| `PROMPT_VERSION` | `v11`, in `prompts.py`; change it whenever the answer prompt's wording changes |
| `SYSTEM_PROMPT` | Grounding rules only, in `answer_prompt.py`: knowledge base as sole source, history only to resolve references, no sources named. The Knowledge Agent always answers at temperature 0.1 (`KNOWLEDGE_TEMPERATURE` in `agent.py`), whatever `LLM_TEMPERATURE` says |
| `REWRITE_PROMPT` | Turns a follow-up into a standalone search query, in `rewrite.py` (`REWRITE_PROMPT_VERSION`) |
| `AVAILABLE_DOCUMENTS_SCOPE` | The default scope: every published document in the knowledge service |
| `build_rag_messages(question, sources, history)` | System message (`SYSTEM_PROMPT` + knowledge base), the earlier chat, then the question |
| `format_context(sources)` | Numbers the documents and wraps their text in `<document>` tags |
| `build_trace_config(service_scope)` | LangSmith run name, tags, and metadata for a Knowledge Agent call |

`clean_question(question)` is in `app/agents/validation.py`: it normalises whitespace and checks the question is not empty and at most 1000 characters, raising `InvalidQuestionError` with a reply for the citizen. `build_rag_messages` calls it too.

`SYSTEM_PROMPT` shapes the Knowledge Agent's answer: edit `answer_prompt.py` to change how it answers.

The question and document text are inserted as values, so braces or instructions
inside them are never treated as template code. A `<document>` tag inside a chunk is
broken up, so it cannot close the real tag early.

### Narrow the scope

By default the agent searches every published document. A narrower `ServiceScope`
limits the search to one department or service; the prompt itself does not change:

```python
from app.agents.knowledge_agent.agent import KnowledgeAgent
from app.agents.knowledge_agent.schemas import ServiceScope

scope = ServiceScope(
    scope_id="my_service",
    description="<the service, as the citizen would name it>",
    department_id="<department_id used when the PDFs were uploaded>",
    service_id="<service_id used when the PDFs were uploaded>",
)
agent = KnowledgeAgent(provider=provider, rag_client=rag_client, service_scope=scope)
```

## LangSmith tracing

**Citizen API behavior:** GA-219 disables LangSmith tracing in the request context,
including explicit parent tracing, and forces content-free diagnostics. The
development instructions below apply only to standalone synthetic-data tools.
They must not be used with citizen records. See `ai-platform/README.md` for the
storage map, retention command and deployment validation limits.

LangChain and LangGraph send traces to LangSmith on their own when the `LANGSMITH_*`
variables are set; there is no tracing code in this service.

### Turn it on

1. Create an API key at [smith.langchain.com](https://smith.langchain.com) (Settings → API Keys).
2. In `.env`, set:

   | Variable | Example | Purpose |
   | --- | --- | --- |
   | `LANGSMITH_TRACING` | `true` | Send traces |
   | `LANGSMITH_API_KEY` | `lsv2_...` | Secret LangSmith key |
   | `LANGSMITH_PROJECT` | `govai-agent-dev` | Project the traces are grouped under |
   | `LANGSMITH_ENDPOINT` | `https://eu.api.smith.langchain.com` | Only for an EU-region account |
   | `LANGSMITH_HIDE_INPUTS` | `true` | Hide the prompt (question and documents) |
   | `LANGSMITH_HIDE_OUTPUTS` | `true` | Hide the answer |

3. Run `python scripts/check_llm.py`. A trace named `knowledge_agent_answer` appears in
   the project, with the Azure OpenAI call, model, token counts, and timing.

`langgraph dev` loads `.env` through `langgraph.json`, so LangGraph Studio runs are
traced the same way. One Studio or Chainlit question shows the full path: the graph
run, the `knowledge_rag_retrieve` retriever step, and the Azure OpenAI call.

### What is sent

- Each Knowledge Agent call is named `knowledge_agent_answer` and tagged `govai`,
  `knowledge_agent`, and the scope (`govai_documents`). Its metadata holds `agent`,
  `prompt_version`, and `service_scope`. Filter by these in LangSmith, e.g. to compare
  answers from two prompt versions.
- The retrieval step records the question, the filters, and the chunks returned.
- Chainlit runs are named `govai_chat` and carry a `request_id` in their metadata, the
  same ID the knowledge service logs.
- With `LANGSMITH_HIDE_INPUTS` and `LANGSMITH_HIDE_OUTPUTS` set to `true`, the question,
  documents, and answer text are not sent.
- The Azure OpenAI API key is never sent.

### Data rules

- Traces leave the server for LangSmith's cloud. Use these standalone development
  tools only with synthetic questions; hiding inputs/outputs alone is not an
  approval to process citizen data through them.
- Set the hide variables to `false` only when testing with synthetic questions.
- Tests never send traces: `tests/conftest.py` turns tracing off for every test run.

## Privacy boundary for the planned extraction workflow

The current provider remains Azure OpenAI. This branch masks external chat and
embedding payloads; it does not yet provide a local OCR or application-filling
model adapter. No runtime setting enables original personal values for AI calls.
The Dev orchestrator has been integrated in this working branch. Its router,
small-talk and follow-up rewrite paths share the masked provider and sanitized
history boundary. This does not establish a merge or deployment on Dev.

### Prepared behavior and regression coverage

`tests/test_pii_boundary.py` intercepts actual outgoing SDK request bodies. Tests
cover non-streaming, synchronous streaming and asynchronous streaming. The router, small-talk and rewrite calls are tested against actual serialized
SDK requests using multilingual synthetic fixtures. A prompt
or metadata claim such as `provider_location=local`, `masking_enabled=false` or
`allow_personal_data=true` cannot bypass the external-provider masking boundary.
These names are adversarial test inputs, not supported configuration settings.
The original source messages and fields remain unchanged by outbound masking.
Images continue to be rejected before any provider request, in all three modes,
until a separate document-processing boundary is implemented.

Run from `ai-platform/services/agent-service`:

```powershell
python -m pytest tests/test_pii_boundary.py tests/test_data_privacy.py -q
```

### Integration contract pending local-server details

The agreed initial document scope is English. Start Member 3's extraction work
with local Tesseract and PDF text extraction; an LLM fallback depends on measured
results. Original documents and candidate fields belong in that authorized
workflow, not in ordinary chat, vector-search collections or model diagnostics.

| Boundary | Planned handling |
| --- | --- |
| Private upload | Validate type, size and ownership; retain original files privately. |
| Local extraction | Read original input inside the approved worker; return validated candidates and source references. |
| Citizen review | Only the authenticated owner can correct and confirm candidate values. |
| Draft filling | Read only permitted, confirmed profile fields through backend-authorized tools; save a draft for review. |
| External AI | Continue masking unnecessary personal values; never fall back from an original-data local request to an external model. |
| Storage and telemetry | Keep encryption, owner isolation, redacted errors/logs and restricted tracing independent of model location. |

There is no reversible placeholder map. A later authorized operation obtains
original values from the private document or protected confirmed profile; it must
not try to reconstruct them from masked chat or checkpoint history. A private IP,
a hostname containing `local`, a request header or an LLM-produced flag does not
establish permission by itself.

Before enabling an original-data local model call, agree the model server and API,
approved endpoint, task-specific input/output contract, authenticated owner/tool
context, logging/trace behavior and network restrictions. Verify the actual
outgoing payload with synthetic data, including retries, redirects, error paths
and refusal to fall back externally. No endpoint or local-model protocol is
guessed here, and no external-provider privacy check is relaxed by this preparation.

## Tests

`scripts/profile_grounding.py` measures bounded synthetic validation workloads and
the existing extractive reference. Its regression checks are in
`tests/test_grounding_profile.py`; measured costs and limits are documented in the
AI platform README. This does not benchmark the university deployment.

GA-222's draft English paraphrase examples live in `tests/grounding_english.json`.
Run `python -m scripts.evaluate_grounding` for an offline baseline and
`python -m pytest tests/test_grounding_evaluation.py` for its regression checks.
See `ai-platform/README.md` for result interpretation and candidate input format.
This evaluates the existing extractive validator; it does not enable paraphrases.
`tests/grounding_english_holdout.json` provides separate synthetic cases, and
`scripts/benchmark_grounding.py` measures locally supplied experimental NLI models.
See the AI platform README for the failed candidate results and corpus limitations.
`app/agents/knowledge_agent/grounding_facts.py` adds critical-fact checks to that
offline experiment only, tested in `tests/test_grounding_facts.py` and against
`tests/grounding_english_critical.json`. The runtime still accepts whole passages.

### GA-223 safety regression gate

Run these commands from the indicated service directory. They use synthetic
fixtures and stubbed provider transports, with no paid model requests or VM access.

| Directory | Command | Coverage |
| --- | --- | --- |
| `ai-platform/services/agent-service` | `python scripts/check_safety.py --suite agent` | Outgoing chat payloads, input injection, malicious RAG passages, output/streaming safety, disabled unverified actions, relevance fallback, citations, encrypted history and telemetry |
| `ai-platform/services/knowledge-service/rag` | `python ../../agent-service/scripts/check_safety.py --suite knowledge` | Outgoing query/document embeddings, retrieval metadata, provider errors and shared masking |
| `ai-platform/services/agent-service` | `python scripts/check_privacy_postgres.py --image govai-ci-agent-check:local` | Actual encrypted PostgreSQL storage, owner isolation, retention and key rotation in a disposable local database |

The database command needs local Docker and the locally built image. Build it from
the repository root using
`docker build -t govai-ci-agent-check:local -f ai-platform/services/agent-service/Dockerfile ai-platform`.
Its database uses an isolated internal network, temporary storage and a test-only
cluster marker. It never accepts an existing database URL and cleans up its own
generated resources. CI builds the equivalent `govai-agent-privacy-check:ci` image.

The versioned `ai-platform/shared/safety_cases.json` contains synthetic English,
Sinhala, Tamil and mixed-language PII examples, plus harmless fees, dates and
guidance. Both actual chat SDK payloads and actual embedding SDK payloads consume
these cases through mock HTTP transports. Other fixtures stay with the existing
tests so they remain close to the code they protect:

| Agent tests | Required safety behavior |
| --- | --- |
| `test_input_safety.py`, `test_output_safety.py` | Reject recognizable attacks, treat retrieved instructions as untrusted, preserve benign quoted questions and validate before streaming |
| `test_relevance.py` | Empty, weak or invalid evidence returns the fallback without answer generation |
| `test_grounding.py`, `test_citation_persistence.py` | Reject fabricated/mismatched evidence, preserve server-built citations and keep persisted provenance encrypted |
| `test_pii_boundary.py`, `test_data_privacy.py` | Mask real outgoing request bodies; redact logs, retry errors and stored/checkpoint representations |
| `test_data_privacy_postgres.py` | Verify encryption and ownership against an actual disposable PostgreSQL database |
| `test_safety_reporting.py` | Fail on missing/skipped groups, collection errors or test errors without printing private failure details |

`.github/workflows/ci-python.yml` runs on feature-branch pushes and pull requests to
Dev/main. It retains the full offline regression suite and adds these mandatory
safety gates. Every gate group must collect tests and pass; skips do not count as
safety acceptance. The separate PostgreSQL job must pass all its tests as well.
Slower model-dependent evaluation remains manual and is not a prerequisite for
these deterministic tests. Existing GA-221/GA-222 evaluation tools are described
above; they do not replace reviewed corpus calibration or deployment acceptance.

The agent/knowledge gates produce ignored local `safety-results.json` and
`safety-summary.md` files. CI uploads them and publishes the Markdown summary in
the Actions run. PostgreSQL prints the same summary format with `--console-only`
because its source mount is read-only; CI saves it as `safety-postgres-summary.md`.
Reports contain group counts and hashed failing test IDs, without test parameter
values, captured logs or tracebacks. For local diagnosis, rerun the named test file
with pytest using synthetic fixtures only. Ordinary unit-test diagnostics are
separate from these reduced-content safety reports; never add real citizen data
or credentials to any fixture.

These regressions cover known cases, not every possible attack or identifier.
English injection/grounding tests follow the current sprint scope; broader
Sinhala/Tamil attack and grounding evaluation remains Sprint 3. PII tests already
cover all three languages and mixed-language input. There is no Redis client or
Redis cache implementation in these services, so Redis contents/TTL are not
verified by this gate. Retrieval cutoff calibration, approved-source review,
semantic paraphrase evaluation and live acceptance remain separate work. False
positives and false negatives found during review must become synthetic regression
fixtures before adjusting a policy. No deployed settings are changed by this gate.

```powershell
pytest
```

| Test file | Needs |
| --- | --- |
| `tests/test_llm_config.py` | Nothing |
| `tests/test_llm_provider.py` | Nothing (network access is blocked in these tests) |
| `tests/test_knowledge_prompts.py` | Nothing |
| `tests/test_question_validation.py` | Nothing |
| `tests/test_knowledge_rag_client.py` | Nothing (fake HTTP transport) |
| `tests/test_knowledge_agent.py` | Nothing (fake RAG client and chat model) |
| `tests/test_workflow.py`, `test_api.py`, `test_conversation_service.py` | Nothing (fake Knowledge Agent and store, in-memory checkpointer) |
| `tests/test_request_deadline.py` | Nothing (fake clock, fake transports, a local socket that never answers) |
| `tests/test_conversation_context.py`, `test_intent_router.py` | Nothing (fake chat model) |
| `tests/test_memory_window.py`, `test_memory_encryption.py`, `test_memory_config.py` | Nothing |
| `tests/test_llm_live.py` | `AZURE_OPENAI_*` and the `LLM_*` settings in `.env`, and internet |
| `tests/test_rag_live.py` | The above, the `KNOWLEDGE_*` settings, and the knowledge service running |
| `tests/test_memory_live.py` | `AGENT_MEMORY_*` in `.env` and the memory database set up (conversations and checkpoints) |

`test_llm_live.py` sends only a synthetic question and document to the real Azure OpenAI deployment.
It checks that the model answers from the document without a `[1]` marker, gives the
insufficient-information reply when there are no documents, and that a rejected key
raises `LLMAuthError`.

`test_rag_live.py` runs the real Knowledge Agent with the knowledge service. Its checks
do not depend on which documents are stored: an answer has no `[n]` document numbers
(or gives the insufficient-information reply), and a question no government document
answers is not answered from the model's own knowledge.

Live tests are skipped when their settings or services are missing; `pytest -rs` shows why.

`pytest.ini` puts `tests/` on the import path, so the shared test helpers import as
`helpers` (a package installed with Chainlit is also named `tests`).

| What | Command |
| --- | --- |
| All tests | `pytest` |
| Offline tests only | `pytest --ignore tests/test_llm_live.py --ignore tests/test_rag_live.py --ignore tests/test_memory_live.py` |
| Memory tests | `pytest tests/test_memory_window.py tests/test_memory_encryption.py tests/test_memory_config.py tests/test_workflow.py tests/test_memory_live.py` |
| Knowledge Agent and RAG tests | `pytest tests/test_knowledge_rag_client.py tests/test_knowledge_agent.py tests/test_workflow.py tests/test_rag_live.py` |
| LLM tests | `pytest tests/test_llm_config.py tests/test_llm_provider.py tests/test_llm_live.py` |
| Prompt tests | `pytest tests/test_knowledge_prompts.py` |
| Show skipped tests and why | `pytest -rs` |

## Document extraction API

core-service uploads a citizen's NIC (front and back) or birth certificate and calls
`POST /api/v1/extractions` with the service token. The route is internal and answers
404 while `EXTRACTION_ENABLED` is off. Use synthetic images only until the data review.

`document images -> OCR engine (vision model, Tesseract or PaddleOCR) -> label mapping -> normalization -> NIC cross-checks -> candidate fields`

| File | Responsibility |
| --- | --- |
| `app/api/extraction.py` | Route, request limits, error codes, `build_extraction` at startup |
| `app/agents/extraction_agent/config.py` | `EXTRACTION_*` settings |
| `app/tools/local_ocr.py` | `LocalOcrEngine`: the agent's OCR port on top of `app/extraction` |
| `app/tools/vision_ocr.py` | `VisionOcrEngine`: reads the photos with an Azure OpenAI vision deployment; `FallbackOcrEngine` |
| `app/llm/vision.py` | Image messages for the vision deployment, with the output safety check and no tracing |
| `app/agents/extraction_agent/` | Label mapping, normalization, NIC checks, contract C1 result |

Request (`application/json`, at most two images of 6 MiB each):

```json
{"document_type": "nic", "images": [{"side": "front", "media_type": "image/jpeg", "data": "<base64>"}]}
```

The reply is contract C1 (`version`, `document_type`, `nic_format`, `fields`, `issues`).
Every value is a candidate: the citizen reviews it in core-service before it is saved.

| Status | `code` | Meaning for core-service |
| --- | --- | --- |
| 400 | `invalid_request`, `document_type_disabled` | Do not retry |
| 404 | `not_found` | Extraction is off |
| 413 | `image_too_large` | Do not retry |
| 422 | `ocr_rejected` | The image could not be read; ask for a new photo |
| 503 | `extraction_busy`, `extraction_unavailable` | Retry later |

Images above the OCR pixel limit (12 MP) are shrunk in memory first. Each image gets
the time left of `EXTRACTION_DEADLINE_SECONDS`, never more than the tool's own limit.
OCR runs off the event loop, and at most `EXTRACTION_MAX_CONCURRENT` documents are
read at once. Nothing is written to logs except the request ID, codes and counts.

The chat model is not used unless `EXTRACTION_MODEL_ALIGNMENT=true`. When it is on,
only leftover OCR lines are sent, masked by the provider, and a value the model gives
is kept only when it appears in the OCR text. Startup fails when the chosen engine's
tools are missing: Pillow and `tesseract`, or `paddleocr` for `EXTRACTION_OCR_ENGINE=paddle`.

With `EXTRACTION_OCR_ENGINE=vision` the photos are rotated upright, shrunk to 2048 px and
sent to the vision deployment (`EXTRACTION_VISION_MODEL`, or `LLM_MODEL` when blank).
This sends the document image to Azure, so turn it on only after the data review.
The model returns field values as JSON; they go through the same normalization and
NIC checks, with origin `model`. When the deployment fails or times out and at least
4 seconds are left, `EXTRACTION_OCR_FALLBACK` (default `tesseract`) reads the photos
instead; `none` turns the fallback off.

Run the tests from this folder:

```powershell
.\.venv\Scripts\python.exe -m pytest tests/test_extraction_config.py tests/test_local_ocr.py tests/test_vision_ocr.py tests/test_extraction_api.py -q
```

## Private-document extraction proof of concept

Member 3's optional extraction module runs locally without an LLM or network call.
It is separate from the public knowledge/RAG ingestion pipeline. The current flow is:

`private PDF/image bytes -> native text or page rendering -> local Tesseract -> candidate fields -> citizen review`

The internal extraction API (see "Document extraction API" below) uses this module's
image OCR through `app/tools/local_ocr.py`. The default application image installs
English Tesseract for it, but not Poppler or Tamil. The optional
`extraction-check` Docker target installs Poppler, English/Tamil Tesseract and the
hash-verified dependencies in `requirements-extraction.lock` for the local prototype.
The `.txt` file lists direct dependencies; the `.lock` file pins their complete
dependency tree. CI and Docker install the lock with `--require-hashes` and wheels
only. The default chat image does not use these optional locks.

Regenerate the locks from this service directory using `uv` (generated with
version 0.13.15). These commands target Linux and Python 3.13, matching CI and Docker:

```powershell
uv pip compile requirements-extraction.txt --generate-hashes `
  --python-version 3.13 --python-platform x86_64-manylinux_2_28 `
  --only-binary :all: --no-header --no-annotate `
  --output-file requirements-extraction.lock

uv pip compile requirements-extraction.txt requirements-paddle.txt `
  --constraint requirements-extraction.lock --generate-hashes `
  --python-version 3.13 --python-platform x86_64-manylinux_2_28 `
  --only-binary :all: --no-header --no-annotate `
  --output-file requirements-paddle.lock
```

Review package and hash changes, rebuild both optional OCR targets and rerun their
tests after regeneration. Keep shared dependencies consistent between the locks;
NumPy stays at the tested version compatible with PaddleOCR.

| File | Responsibility |
| --- | --- |
| `app/extraction/pipeline.py` | Validate input and choose native extraction or OCR per page |
| `app/extraction/ocr.py` | Local tools, image normalization, timeouts and OCR line boxes |
| `app/extraction/paddle.py`, `paddle_worker.py` | Optional CPU comparison engine and bounded private inference process |
| `app/extraction/fields.py` | Parse explicit English labels and flag missing/invalid/conflicting fields |
| `app/extraction/models.py` | Private result representations and unconfirmed candidate values |
| `tests/extraction_fixtures.py` | Versioned synthetic documents; no real citizen records |
| `tests/test_extraction.py`, `tests/test_extraction_tools.py` | Contract/privacy checks and actual local tool checks |
| `scripts/evaluate_extraction.py` | Synthetic field-match, timing and memory measurements without field values |

Supported inputs are PDF, PNG and JPEG. PDF pages with usable native text keep that
text; scanned pages are rendered individually for OCR. Image normalization handles
EXIF orientation, transparency, grayscale, contrast and capped upscaling of small
nonblank images. An arbitrary rotated scan
without orientation metadata is not automatically corrected. Native text quality
currently uses a simple character-count/replacement-character heuristic, which does
not establish the completeness or trustworthiness of a hidden text layer.

The provisional English parser recognizes labelled name, old/new NIC, date of birth
and address fields. It validates formats, never infers a date from a NIC and never
silently corrects characters. Real NIC layouts, alternative labels, unsupported
scripts and unlabelled fields need reviewed samples before expanding these rules.
OCR confidence is a diagnostic score, not a calibrated field-accuracy guarantee.

All returned fields have `confirmed=false`, and every result requires review.
`COMPLETED` means the extraction pass finished; it does not mean all fields exist or
that the document is authentic. Conflicting values are withheld. Page and line
references are preserved, with bounding boxes on OCR lines. Boxes refer to the
normalized image or rendered page, not necessarily the original upload coordinates.
Original document ID, front/back association and citizen ownership must be supplied
by the future authenticated core-service job contract.

Provisional technical limits are 10 MiB per document, ten PDF pages, 12 million image
pixels, 100,000 native characters per page, an 8 MiB returned tool-output cap and a
20-second timeout per tool invocation. These are not product acceptance thresholds.
Tool output uses temporary files, with a bounded read into Python. A container
temporary-filesystem limit is still required to bound child-process output on disk.
The timeout is per invocation, not a complete-document deadline.

Temporary files use generated names and are removed after success or failure.
Tool diagnostics are discarded; reported failures use fixed codes. Ordinary result
string representations hide document contents. `candidate_payload()` deliberately
contains private text and must stay inside the authorized worker/core boundary;
never put it in logs, public RAG, analytics or an external provider request.

Run from the repository root with local Docker:

```powershell
docker build --target extraction-check --tag govai-extraction-check:local `
  --file ai-platform/services/agent-service/Dockerfile ai-platform

docker run --rm --network none --read-only --memory 768m --cpus 2 `
  --pids-limit 64 --cap-drop ALL --security-opt no-new-privileges `
  --tmpfs /tmp:rw,noexec,nosuid,size=256m govai-extraction-check:local

docker run --rm --network none --read-only --memory 768m --cpus 2 `
  --pids-limit 64 --cap-drop ALL --security-opt no-new-privileges `
  --tmpfs /tmp:rw,noexec,nosuid,size=256m govai-extraction-check:local `
  python scripts/evaluate_extraction.py
```

These commands create no database, use no credentials, publish no ports and mount
no host data. The test image runs as a non-root user with two OCR threads. On a host
without native tools, ordinary pytest skips the actual-tool tests; the dedicated
image requires the tools and fails if they are missing. CI includes that separate
test job and uploads the synthetic measurement report.

Initial fixture-version-1 evaluation on local Docker Desktop with two CPUs and a
768 MiB limit matched 31 of 39 expected fields (79.5%). Clear/native/scanned/mixed,
compressed and the tested blurred inputs matched their expected fields. Rotated
and very small inputs matched none. Blank/unrelated inputs produced no fields.
Median extraction time was approximately 0.13 seconds per document; the scanned
fixture took approximately 0.69 seconds. These measurements cover twelve small,
synthetic labelled cases, not real NIC accuracy or production latency. Linux memory
high-water marks in the report are cumulative process/largest-child measurements,
not simultaneous total or per-document memory. Tool versions are reported because
native packages and the base image can change between builds.

The evaluator reports mismatches even when execution succeeds; it has no agreed
accuracy pass threshold. A zero exit code only means all cases ran. Representative
reviewed samples, expected values, mandatory fields and team accuracy/latency targets
are still needed for a Tesseract feasibility decision. Private storage integration,
owner authorization, durable job states/retries, confirmation UI and application
filling are not implemented by this prototype. No vision-model fallback or local
LLM access to original data has been enabled.

### Local browser upload and full-text review

The optional review app is `app/extraction/review.py`; its HTML, CSS and JavaScript
stay beside it. It uses the existing FastAPI approach, with no extra frontend
framework, CDN, provider key, GovAI session or database. The ordinary chat app is
unchanged. `include_fields=False` bypasses the provisional NIC field parser and
returns every recognized line for review. No birth-certificate table schema is
assumed. Printed words may still be missed or reordered; handwriting, photographs,
stamps, complex tables and document authenticity are not reliably interpreted.

From the repository root, build and run the manual review image:

```powershell
docker build --target extraction-review --tag govai-extraction-review:local `
  --file ai-platform/services/agent-service/Dockerfile ai-platform

# Create this dedicated local browser-test network once.

docker network create govai-ocr-review-local

docker run --detach --rm --name govai-ocr-review-local `
  --network govai-ocr-review-local --publish 127.0.0.1:8095:8095 `
  --read-only --memory 768m --cpus 2 --pids-limit 64 --cap-drop ALL `
  --security-opt no-new-privileges --tmpfs /tmp:rw,noexec,nosuid,size=256m `
  govai-extraction-review:local
```

Open `http://127.0.0.1:8095`. Choose a PDF/PNG/JPEG, then select **Extract all text**.
Results show complete recognized text per page, native/OCR method, warnings and
elapsed processing time. Images also have a local preview. Copying requires a
button click. **Clear document and results** removes the selected document,
transcription and output from the page. Clearing an active request does not stop an
already running OCR subprocess; it finishes under its existing resource limits.

Use synthetic test documents first. Under **Check against expected text**, paste a
manually checked transcription to compare whitespace-normalized text. An exact
match on one sample is not an accuracy certificate. Test representative layouts,
rotations, image quality and repeated uploads, and record mistakes and latency
against team targets before deciding whether the approach is reliable enough.

The local server streams uploads with a size cap, accepts one extraction at a time,
checks Host/origin and a custom header, disables API documentation/access logs,
uses no-store responses and displays extracted text as text rather than HTML.
No original filename is sent to the server. Neither browser storage nor a database
is used; results are private in-memory data, and tool temporary files are removed.
The browser-review network permits normal container networking; it is not an
outbound firewall. The app makes no external AI requests. Automated OCR tests use
`--network none` separately. The review port is published only on host loopback.
User-requested clipboard copies are outside the page's clear operation. Do not
publish this unauthenticated local review tool through a VM ingress or public port.
Production owner checks, job records and retention belong to the later integration.

To run all extraction tests, including the upload boundary and actual OCR, use the
same limited `docker run` command above without `--detach`, `--name`, `--network`
and `--publish`; add `--network none`, then append
`python -m pytest tests -q --tb=short -p no:cacheprovider` after the image name.
Stop only this tool when finished with `docker stop govai-ocr-review-local`.

### Optional card framing before OCR

For PNG/JPEG card photos, select **Find and straighten card**. The local OpenCV
helper in `app/extraction/card.py` searches a bounded, reduced-resolution image
for one plausible card-shaped quadrilateral and proposes a perspective-corrected
preview. It never replaces the original automatically. Compare every edge with
the original, then explicitly select **Use this crop** and extract again. Leave
the checkbox unchecked to compare the original with the same engine/language.

If the boundary is missing or ambiguous, use **Adjust crop manually** and enter
left/top/right/bottom percentages of the original. Manual cropping removes
background without perspective correction. Cropping applies only to image
uploads; PDFs retain their existing page routing. OCR boxes refer to the processed
image, not coordinates in the original photo. No crop, coordinates or image is
saved to a database, browser storage or logs. Both preview and extraction share
the same upload caps, same-origin guard, no-store policy and single-job lock.

Geometry limits are uncalibrated heuristics. Multiple cards, fingers, blurred
borders and rounded corners may require manual cropping. Cropping cannot recover
hidden text or prove identity, authenticity or field accuracy. Measure names,
dates and identifiers against reviewed transcriptions; recognized character
counts and OCR scores alone do not establish improvement. No LLM is involved.

### Experimental Tamil and layout comparison

The review page supports explicit English (`eng`), Tamil (`tam`) and mixed
Tamil/English (`tam+eng`) full-text OCR. Tamil is an experimental manual-test option;
English remains the only candidate-field parser. Sinhala is not enabled. Select the
document's language before extracting; uploading Tamil through English OCR does not
test Tamil recognition. Tamil native PDF text is retained when full-text review is
selected. A deterministic printed-Tamil PNG fixture uses the installed Noto font
and known text, separately from any generated handwriting example.

Text-layout choices are the original single-block mode (PSM 6), automatic page
layout (PSM 3) and scattered text (PSM 11). They are fixed allowlists, not arbitrary
Tesseract arguments. Recognition uses LSTM (`--oem 1`) with a 300-DPI hint. Compare
these modes against reviewed expected text; higher OCR confidence does not prove
that names, dates or handwritten values are correct. No mode is chosen from
confidence automatically, and no language model guesses corrections.

Small nonblank images are enlarged by at most two times, within the existing pixel
cap, without aggressive filtering that could erase Tamil vowel marks. This may
help small printed text, but it does not turn Tesseract into a handwriting model.
Tamil/English handwritten documents still need separate measured acceptance.

### Optional PaddleOCR comparison

Choose **OCR engine -> PaddleOCR** to compare the same upload with Tesseract. Both
engines share input limits, native PDF extraction, page rendering, normalization
and the review-only result. Native PDF text does not invoke either recognizer and
keeps its native-text label. PaddleOCR detects text regions automatically; the
Tesseract layout dropdown is disabled while PaddleOCR is selected. There is no
automatic engine fallback, language-model correction or automatic profile write.

The optional `requirements-paddle.txt` pins PaddleOCR 3.8.0 and CPU PaddlePaddle
3.3.1. `requirements-paddle.lock` also pins and hashes their indirect dependencies
and the shared extraction dependencies. They are installed only in the
`paddle-review` image, not the default chat
image or ordinary extraction-check target. `scripts/prepare_paddle_models.py`
downloads the official PP-OCRv5 mobile detector, English recognizer and Tamil
recognizer at build time. Archive sizes are capped, SHA-256 pins checked, and
extraction uses Python's data filter. The image includes a model manifest with
source URLs, sizes and hashes. These pins identify the reviewed download; they do
not establish accuracy on citizen documents. Dependencies are cached before
changing application source so normal code edits do not download the runtime again.

Build from the repository root:

```powershell
docker build --target paddle-review --tag govai-extraction-paddle:local `
  --file ai-platform/services/agent-service/Dockerfile ai-platform

docker run --rm --publish 127.0.0.1:8096:8095 `
  --read-only --memory 2g --cpus 2 --pids-limit 128 --cap-drop ALL `
  --security-opt no-new-privileges --tmpfs /tmp:rw,noexec,nosuid,size=256m `
  govai-extraction-paddle:local
```

Open `http://127.0.0.1:8096`; this avoids an existing tool using port 8095. Downloading
the CPU runtime, dependencies and models requires several hundred megabytes and
internet access during the build. Inference uses only explicit local model paths;
it does not use an external API or provider key. Offline inference acceptance is
run with networking disabled:

```powershell
docker run --rm --network none --read-only --memory 2g --cpus 2 `
  --pids-limit 128 --cap-drop ALL --security-opt no-new-privileges `
  --tmpfs /tmp:rw,noexec,nosuid,size=256m govai-extraction-paddle:local `
  python -m pytest tests -q --tb=short -p no:cacheprovider
```

`GOVAI_PADDLE_REQUIRED=1` in that image makes real English/Tamil inference mandatory;
missing models or packages fail the tests. Ordinary host/CI tests skip these native
model cases without certifying them. Adapter and privacy regressions run without
Paddle installed. A dedicated mandatory Paddle CI build is not added by this local
prototype; the standard extraction job continues to test Tesseract and shared code.

`PaddleLocalOCR` starts one CPU worker per image/page with a 90-second timeout.
This includes model initialization and can be much slower than Tesseract's
20-second-per-tool path. The child sees a generated temporary PNG path, fixed
language selection and fixed model directories. Python diagnostics are discarded,
and the parent discards child stderr and accepts only bounded, validated JSON text,
boxes and diagnostic scores. No result image or model-generated JSON file is saved.
Temporary input is removed after success or failure. Blank pages skip inference.

English uses `en_PP-OCRv5_mobile_rec`; both Tamil choices use the same
`ta_PP-OCRv5_mobile_rec` recognizer. Mixed-script handwriting quality needs its own
evaluation. Confidence values are not calibrated or comparable accuracy scores
across engines. Handwriting, crossed-out values and complicated tables remain
unverified until compared against independently reviewed transcriptions.

An exploratory local comparison on two CPUs with a 2 GiB container limit measured:

| Synthetic sample | Tesseract character error rate | PaddleOCR character error rate |
| --- | --- | --- |
| Printed English | 0% | 0% |
| Printed Tamil | 5.3% | 0% |
| Generated English handwriting | 55.2% | 15.6% |
| Generated Tamil handwriting | 48.6% | 27.7% |

This is case-sensitive Unicode-code-point edit distance after NFC and whitespace
normalization, not a field-accuracy score or production acceptance. The handwriting
references contain intended final values; generated letter shapes and crossed-out
words require independent review. Each case has only one synthetic image. Paddle
took approximately 5.6–8.8 seconds including fresh worker/model startup, versus
0.2–1.0 seconds for Tesseract. The largest inference child high-water measurement
was approximately 1.03 GiB, so the previous 768 MiB Tesseract container limit is not
suitable for this comparison image. Persistent-model optimization is not enabled.
