# GA-201 integration with Dev

Date: 1 December 2026. PR 64. Feature head af51df9; Dev ba2ee86.

## Resolution

Resolved the 22 merge-conflicted paths by combining profile/templates/streaming
with Dev's tab-owned sessions, notifications shell, Azure provider and agent-owned
conversation persistence. Dev's knowledge prompt files are retained without edits.
The removed ApplicationHeader remains removed; profile navigation is available in
the sidebar and account menu. The GovAI Plus card and compact conversation column
are retained. Static template previews do not request authenticated notifications.

Profile transport now participates in Dev's exclusive session coordination and
CSRF tab-ownership check, including reads and photo reads. A stale tab cannot
silently read another citizen's profile after account replacement. The missing
notification issuer configuration field was restored to match Dev's validated
notification wiring. Startup readiness checks include every enabled feature.

Independent branches used migration journal version 7 for three different SQL
files. Outbox/checkpoints retain 7/8; details/registration expiry now use 9/10.
Original SQL bytes remain unchanged. Under the shared migration lock, explicit
migration commands relocate recognized legacy details/expiry records without
reapplying their SQL; unknown checksums and occupied target versions fail closed.
See auth-service README before enabling features on an existing database.

## Streaming and cancellation boundary

Stateless agent chat supports the existing validated NDJSON stream and supported
disconnect cancellation. Memory-enabled agent chat deliberately returns Dev's
normal JSON response, even when NDJSON is requested. The conversation is owned,
completed and persisted through Dev's existing transaction flow before returning
an answer. Web/mobile accept this JSON fallback without resending the question.
Memory-backed cross-citizen access is still rejected.

Stop aborts the client request promptly. For memory-enabled JSON calls it does
not guarantee cancellation of synchronous backend/provider work or persistence.
Do not claim full memory streaming, backend cancellation or safe automatic retry
after an ambiguous memory request. Those need a coordinated memory execution
lifecycle, not direct async use of Dev's separate-loop checkpoint bridge.

## Verification

- Agent: isolated environment using unchanged Dev requirements; `python -m pytest
  -q`: 372 passed, 26 skipped, 7 subtests passed. Includes memory JSON fallback
  on stream Accept and rejection of a different citizen's conversation ID.
- Auth/core/notification services: `go test ./... -timeout 90s` and `go vet ./...`
  pass; shared notification contract tests pass. Notification SMTP cancellation
  had one timing failure under concurrent load; isolated and full uncached reruns
  passed without production changes or relaxed assertions.
- Web: `npm run build`, `npm run lint`; Node checks for profile/chat transport,
  streaming, interactions, templates, notifications and session activity pass.
- Browser: `GOVAI_FIXTURE_FRONTEND_URL=http://localhost:5173 node
  scripts/integration/check-merged-chat-profile-browser.mjs` and
  `check-chat-stop-browser.mjs` pass. Real login/tab ownership, profile save and
  read-only fields, notification routes, JSON fallback templates, T01-T08 gallery,
  desktop/390px layout and Stop/retry/keyboard/44px target were checked using
  synthetic HTTP fixtures. Browser screenshots are under ignored
  `node_modules/.tmp/pr64` and `node_modules/.tmp/ga265`.
- Mobile: `npm run typecheck`; integration checks for message templates, template
  matrix, chat interactions, profile and conversation IDs pass. These simulate
  components/transport, not a physical phone or screen reader.

## Remaining verification

Docker's local engine was unavailable. Opt-in PostgreSQL, Keycloak, SeaweedFS,
RabbitMQ, live Azure and real-device tests were not run. New optional-migration
tests cover all six application orders and both recognized legacy version-7
upgrades; they compile but are skipped until the documented isolated database
environment is supplied (`GOVAI_DB_TEST=1`). No live data or schema was changed.
The Dev notification client intentionally reports unavailable until its BFF
contract is implemented; this merge preserves that behavior without mock data.
No GA-289 external actions or prompt-template changes were introduced.

Conflict resolution is local until a merge commit is created and pushed to the
feature branch. Do not force-push or merge PR 64 into Dev as part of this repair.
