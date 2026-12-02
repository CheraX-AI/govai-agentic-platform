# GA-264 response streaming verification

> Integration update: see [GA-201 Dev merge status](ga201-dev-merge-status.md).
> Memory-enabled chat uses JSON fallback; backend Stop is not guaranteed for that path.

Date: 1 December 2026. Synthetic test data only; not government guidance.

## Implemented

- Optional version 1 NDJSON on the existing authenticated agent/core/web path.
- Web and mobile show progressive literal text, explicitly marked incomplete.
- Source controls and validated template cards appear only after the final reply.
- The same response is accepted as JSON from older servers; no duplicate fallback request.
- Interrupted text remains incomplete with existing explicit Retry; New chat/logout
  ignore stale callbacks. Manual-reading scroll behavior is preserved.
- Prompt files, citation-removal policy, auth architecture, package lockfiles and
  environment variables remain unchanged. No maps/contact/document actions added.

See [shared transport contract](../../backend/pkg/chatcontract/streaming-contract.md)
for exact frames, limits and deployment boundary.

## Reproducible checks

From `app/web`:

```powershell
npm.cmd run build
npm.cmd run lint
node --experimental-strip-types scripts/integration/check-chat-streaming.mjs
$env:GOVAI_FIXTURE_FRONTEND_URL='http://127.0.0.1:5173'
node scripts/integration/check-chat-streaming-browser.mjs
```

The browser check requires the local web development server on port 5173 and
uses the existing Edge test helper. It never calls a real auth or AI service.

Client tests cover 42 web/native parser/API cases plus hook assertions: first text
before final, byte-split UTF-8 punctuation, legacy JSON, unsupported frames/version,
out-of-order/missing final, oversized text/frames, abort, source rejection,
presentation fallback and stale progress after reset. Native interaction tests
also check partial/error/edit/retry/final state and late callbacks.

Browser checks verify incomplete/final UI, source gating, interrupted response,
New chat during progress and 390px overflow. Screenshots and measured fixture
timings are generated under ignored `node_modules/.tmp/ga264/`:
`web-partial.png`, `web-complete.png`, `web-interrupted.png`,
`web-partial-390.png`, `browser-report.json`.

Latest synthetic browser run: first visible content 261ms; completion 1,897ms.
This uses deliberately scheduled fixture callbacks; it is not a model, RAG,
network or production latency benchmark and does not establish a 3-second SLA.

Backend: run `go test ./...` and `go vet ./...` in `backend/pkg/chatcontract`,
`backend/services/core-service` and `backend/services/auth-service`.
Tests exercise real local TLS transports, flush-before-final, service credentials,
web CSRF/origin/cookie rejection, JWT authentication and owner-only conversations,
interrupted streams, strict malformed-frame rejection and legacy JSON.

Agent: run `python -m pytest -q` in `ai-platform/services/agent-service` after
installing its existing `requirements.txt` into an isolated environment.
`tests/test_streaming.py` covers actual FastAPI/LangGraph integration with synthetic
agents and provider/citation chunking. Dependency-free algorithm checks can also run
with `python tests/test_streaming_stdlib.py`; AST-isolated tests do not substitute
for framework integration.

Mobile: `npm.cmd run typecheck`,
`node scripts/integration/check-chat-interactions.cjs`,
`node scripts/integration/check-message-templates.cjs`,
`node scripts/integration/check-native-session.cjs`,
`npm.cmd run export:android`. Android export verifies bundling, not an APK or
physical-device streaming result.

## Verification results

- Full agent suite in the approved isolated Python 3.12 environment: **204 passed,
  5 skipped, 7 subtests passed**. The skipped tests are live integration tests.
  This includes actual installed FastAPI/LangGraph streaming with fake agents,
  source-marker chunking and existing non-streaming behavior.
- Go shared contract, core and auth suites: passed; `go vet ./...` passed in all three.
- Web build and lint: passed. Streaming parser/API matrix: 42 cases passed, plus
  hook progress/error/reset assertions. Existing 42 template compatibility cases passed.
- Streaming browser and existing chat-control browser suites: passed. Partial/final
  screenshots inspected at desktop and 390px; existing GovAI font family retained.
- Native type check, updated interaction simulation, message renderer/session
  regressions: passed. Android export: 766 modules, 74 assets; bundle
  `index-4daf8c9678dbc7034b6e226fd30d5916.hbc`. No APK was generated.

The default Python installation lacked dependencies. With explicit approval, the
unchanged pinned requirements were installed into the separate project-workspace
`govai_work/ga264-agent-env` environment. Neither system Python nor repository
dependency manifests were altered.

## Review preview

Run the web development server, open `/preview/chat?tools=1`, choose **Synthetic streaming
reply** or **Synthetic interrupted stream**, and send a question. This is an
isolated development preview; production login/chat remains separate.

## Remaining integration checks

- Physical Android/Expo streaming, large text, keyboard/safe areas and TalkBack;
  native tests are component/transport simulations, not device measurements.
- Live authenticated deployed route with the configured RAG/NVIDIA model, realistic
  first-content latency, reconnect/offline behavior and deployed proxy buffering.
- Real returned citation/presentation data. Current agent deliberately strips
  citation numbers and does not emit presentation blocks; that policy is unchanged.
- GA-265 upstream cancellation/acknowledgement. Client abort is not proof that
  the model stops computing or charging.

No commit or push is performed by these checks.
