# GA-201 SonarQube quality remediation

Reviewed 1 December 2026. PR 64, analyzed head da66e6e. The public SonarQube API
reported 26 open findings, security/reliability D and new-code duplication 12.6%.
This is a remediation record, not a claim of a passing remote analysis.

## Changes

- Removed every reported `new Function` test loader. Test modules now compile
  repository-owned TypeScript through Node's module machinery using explicit
  dependency stubs and a real-path fence. This is trusted test execution, not
  a sandbox or a facility available to RAG answers/application input.
- Web and mobile re-export the same pure template validator, safe Markdown,
  copy formatter and bounded NDJSON parser from `app/shared/chat`. Platform
  authentication/UI paths stay in their existing client folders. No schema,
  prompt, citation policy or English-only scope change.
- Explicit alphabetical comparators replace default fixture/protocol sorting;
  the missing generic CSS font family is restored.
- Forward-only Markdown link parsing and cell-based table delimiter parsing
  replace backtracking expressions. Markdown parsing uses a cursor loop rather
  than mutating a for-loop index. Agent unfinished-citation buffering is linear
  and is regression-tested against the existing final policy.
- Reusable static preview pieces/icons/disabled actions replace repeated JSX.
  Exact server-rendered HTML equality was verified for all eight T01-T08 cards
  before and after both extraction passes. No external actions were connected.
- Native scroll buttons, visible on keyboard focus, replace passive regions
  with tabIndex. Source controls and dialogs retain their existing behavior.
  The static gallery sidebar is inert rather than intercepting navigation on
  a passive div.
- Shared Go cancellation fixtures retain before/after-first-text, repeated
  cancellation, prompt return and upstream-disconnect assertions in both
  service packages. Sync/async agent streams share bounds/final integrity state.
- Vite and Metro include the pure shared dependency. Web Docker builds use
  app/ as their context and mount shared/chat read-only in development; mobile,
  test tooling, environment files and private keys are excluded from the image
  context. No dependencies were added.

## Verification

Web build/lint; web/native contract, streaming, interactions and template matrix;
profile and product-UI fixtures; browser desktop/390px, T01-T08, keyboard scroll
controls and Stop; mobile typecheck and Android bundle export; agent suite;
auth/core/chatcontract Go tests and relevant vet checks were run.
Screenshots use synthetic HTTP fixtures, not a live RAG answer. Android bundle
export is not an APK or physical-phone check. Live database/provider tests remain
opt-in. Docker image execution is unverified without a running local engine.

No quality gate threshold, rule or analysis exclusion was weakened. The new
duplication percentage and issue statuses must be confirmed by SonarQube on the
next pushed revision. No local test can certify that remote result.

## Reproduce key checks

From app/web: `npm run build`, `npm run lint`, and Node (with TypeScript stripping)
scripts/integration/check-template-safety.mjs, check-template-matrix.mjs,
check-chat-streaming.mjs and check-chat-interactions.mjs. With a local Vite server,
set GOVAI_FIXTURE_FRONTEND_URL=http://localhost:5173 and run
check-merged-chat-profile-browser.mjs and check-chat-stop-browser.mjs.
From app/mobile: `npm run typecheck`, `npm run export:android` and existing
scripts/integration/check-message-templates.cjs, check-template-matrix.cjs,
check-chat-interactions.cjs, check-profile.cjs and check-product-ui.cjs.
From agent-service: `python -m pytest -q` in the isolated project environment.
From auth-service, core-service and backend/pkg/chatcontract: `go test ./...`.
