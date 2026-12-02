# GA-265 Stop response

> Integration update: see [GA-201 Dev merge status](ga201-dev-merge-status.md).
> Memory-enabled chat uses JSON fallback; backend Stop is not guaranteed for that path.

Date: 1 December 2026. Synthetic fixtures and local test servers only.

## Behavior

- During a pending web request, Stop replaces Send in the existing composer position.
  It is a labelled, keyboard-operable 44px button. The mobile counterpart uses the
  existing 48dp target and maroon/white square styling.
- Stop aborts the active client request immediately. The loading state ends; late
  progress, final replies and errors from that attempt cannot enter the conversation.
  Repeated Stop has no effect after the active attempt is cleared.
- Partial text remains selectable and explicitly stopped/incomplete. No completed
  AI message, citation card or copy-success state is created from partial content.
- Retry is explicit and reuses the existing citizen turn. The existing warning that
  the earlier request may have been processed remains. New questions can be sent.
  A retry/new question replaces the transient partial display; Stop does not save
  partial responses or introduce message-history persistence.
- Stop after completion is unavailable/no-op. Send and Stop have distinct element
  identities so a second click on the old Stop cannot submit a prepared next draft.

## Supported cancellation path

Client abort → existing request context in auth gateway/core → HTTP connection to
agent closes → ASGI disconnect watcher cancels the async graph producer → async
retrieval/model await is cancelled and request-owned connections/iterators close.

The agent's streaming route now uses asynchronous LangGraph/retrieval/model
execution. It preserves the synchronous JSON path, retrieval fields/scopes, prompt
builder, citation-removal policy and NDJSON version 1 final validation. No new
public cancellation endpoint, citizen identifier, credential flow or environment
variable is introduced. Cancellation belongs to the already authenticated request.

An ASGI watcher is active even before the first token. It uses a single producer
cancellation; repeated level cancellation was found to interrupt graph cleanup in
testing. Cleanup is shielded and bounded. It does not emit a final answer or error
frame after a client disconnect.

The UI acknowledges that GovAI stopped receiving/displaying the response. Closing
the provider HTTP connection is not a provider-side cancellation acknowledgement
or proof that remote computation/billing stopped. No such claim is shown. Older
JSON/synchronous upstreams may keep processing until their existing timeout; local
Stop still aborts waiting and fences late UI output.

## Verification

From `app/web`:

```powershell
npm.cmd run build
npm.cmd run lint
node --experimental-strip-types scripts/integration/check-chat-interactions.mjs
node --experimental-strip-types scripts/integration/check-chat-streaming.mjs
$env:GOVAI_FIXTURE_FRONTEND_URL='http://127.0.0.1:5173'
node scripts/integration/check-chat-stop-browser.mjs
node scripts/integration/check-chat-controls-browser.mjs
node scripts/integration/check-chat-streaming-browser.mjs
```

Browser tests use the existing local Vite server and Edge helper. Only the explicit
developer URL `/preview/chat?tools=1` contains synthetic test controls; no banner or
fixture selector was added to normal routes. Stop tests include keyboard activation,
accessible name/target, before/after partial text, double Stop with a prepared draft,
retry without duplicate citizen turns, subsequent send and 390px page overflow.
Screenshots: ignored `node_modules/.tmp/ga265/stopped-desktop.png`, `stopped-390.png`.

From `ai-platform/services/agent-service`, in the existing isolated test environment:

```powershell
python -m pytest -q
```

`tests/test_cancellation.py` checks actual FastAPI ASGI disconnects with the real
compiled async graph during retrieval, before the first token and after text.
It checks no final/error frame on cancellation, async/sync answer-policy parity,
short-question advice, retrieval cancellation and the installed NVIDIA SDK against
a local SSE server. The SDK test observes its local HTTP connection closing after
task cancellation. It does not contact NVIDIA or measure remote generation cost.

From core-service and auth-service: `go test ./...` and `go vet ./...`.
New `cancellation_test.go` fixtures prove upstream HTTP disconnection before/after
text; existing authentication/CSRF/ownership and compatibility suites are retained.

From `app/mobile`: `npm.cmd run typecheck`,
`node scripts/integration/check-chat-interactions.cjs`,
`node scripts/integration/check-product-ui.cjs`,
`node scripts/integration/check-message-templates.cjs`,
`npm.cmd run export:android`.
Native interaction simulations check repeated Stop, retained partial text, stale
callbacks, retry without duplicate questions, subsequent send and a 48dp Stop target.

## Results recorded

- Agent full suite: **210 passed, 5 skipped, 7 subtests passed** in the isolated
  environment, including the six cancellation integration cases. Skips are live tests.
- Web build/lint, state/42-case streaming transport checks and three browser suites:
  passed. Stop screenshots at desktop/390px were visually inspected.
- Go core and auth suites passed; `go vet ./...` passed. One pre-existing 40ms core
  timeout-boundary fixture returned 503 during concurrent Python/Metro/Go builds;
  the full core suite passed when rerun alone. No backend production code was changed
  to accommodate that timing-sensitive fixture.
- Native type check, interaction/Stop/registration/template/session simulations and
  Android export passed. Export: 766 modules, 74 assets, bundle
  `index-fa66ab16e14db2c704199ed690be667f.hbc`; not an APK.

## Remaining checks

- Physical Android/Expo and TalkBack/desktop screen-reader interaction.
- Live authenticated deployed path, disconnect propagation through its proxy/CDN,
  actual model cancellation behavior and realistic response timing.
- No APK or provider cancellation API/acknowledgement is implemented here.

Prompts, dependency manifests, environment variables and external action integrations
remain unchanged. No commit or push is performed by these checks.
