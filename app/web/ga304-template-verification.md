# GA-304: template verification record

> Current scope (1 December 2026): recent chat rendering and test examples are English-only. Earlier multilingual verification below is historical and no longer describes the current template fonts or fixtures. See [English-only scope](ga201-english-only-status.md).

Run date: 1 December 2026 (Asia/Colombo). Base implementation commit:
`e139629` (GA-262). GA-304 adds tests, synthetic fixtures and documentation only;
production UI, agent prompts, backend code, schemas, dependencies and environment
files are unchanged. No commit or push is performed by this task.

## Automated results

| Area | Result and actual coverage |
| --- | --- |
| Cross-client contract matrix | 42 passing comparisons: valid/core/multilingual cases, malformed and future blocks, ID/Unicode/date/table/byte limits, copy parity and shared Go fixture compatibility |
| Browser matrix | 53 passing gallery/response cases: eight designs at five viewport sizes, plus 13 renderer/response fixtures |
| Native matrix | 13 renderer/fallback component-tree cases plus all eight gallery trees; source/copy naming, minimum target-height styles, text scaling/truncation settings and disabled action slots |
| Shared Go contract | Existing `backend/pkg/chatcontract` tests pass; shared fixture matches client test fixture |
| Web build/lint | Pass; no new dependency |
| Web regressions | Existing template, citation, chat-control, conversation-ID, authentication, profile, recovery and reset API checks pass |
| Mobile regressions | Type-check and existing template, chat-control, recovery, conversation-ID, native-session, profile, registration and session-foundation checks pass |
| Android export | Current app exports successfully; this is not an APK or a physical-device test |

These counts describe different test layers and reuse some fixtures. They are not
a count of unique real-world documents or a complete accessibility certification.

### Browser viewports

T01–T08 are checked individually at 1440×900, 1024×768, 768×900, 390×600 and
320×568. Checks assert no horizontal page overflow and no active preview actions.
Long multilingual content is also rendered through the protected chat with a
synthetic API relay at 1440, 390 and 320 CSS px widths. Wide tables scroll inside
their container. The composer is reachable by natural scrolling in the short
layout. The shared message column preserves the approved citizen-right/AI-left
arrangement.

At 320×568, header and conversation controls consume substantial vertical space;
page/conversation scrolling is necessary. This is recorded as a usability-review
item, not hidden by a claim that all content fits in one screen.

### Safety, evidence and compatibility

- Script/image/SVG markup and unsafe Markdown URLs render as inert content.
  No injected script, iframe, image handler or active link is created.
- Unsupported actions/future versions, missing fields and invalid tables fall
  back to the complete legacy answer. A blank base answer remains an explicit
  empty-response error, not a successful grounded response.
- Existing tests retain source-to-message associations, missing references,
  known/unknown pages, source switching, clipboard fallback and New chat guards.
- The source dialog appears in the browser accessibility tree with a named Close
  button; reverse Tab remains inside the dialog. Existing tests cover forward
  Tab, Escape and focus restoration. Citation buttons have measured 44 px bounds
  in the browser. Reduced-motion CSS disables decorative typing animation.
- Native tests inspect 48 dp control styles and confirm guidance text does not
  disable font scaling, cap the font multiplier or truncate with numberOfLines.
  They do not measure native hit rectangles or execute a native screen reader.
- Sinhala/Tamil fonts load in the browser, individual native font selection is
  checked, and long English/Sinhala/Tamil text is retained without page overflow.
  Font loading and screenshots do not certify translation or glyph shaping.
- A trusted disabled client-side action-slot placeholder fits the native
  renderer; T02–T07 web action-card previews reflow. Actual GA-289 action binding
  and verified data are unavailable and are not claimed as integrated.

## Fixture provenance

`scripts/integration/template-matrix.fixture.json` is mirrored under both clients.
All 13 entries are synthetic examples. They contain no approved fees, contact
records, eligibility decisions or government-document claims. The existing
six-block fixture is compared with `backend/pkg/chatcontract/testdata/presentation.json`.

No approved real RAG-document fixture set was supplied or identified in the
reviewed test sources. Real-document provenance, claim-to-page accuracy and
permission to use realistic excerpts remain a team integration requirement.
Do not relabel the supplied design-pack handbook strings as verified RAG evidence.

## Reproduce

From `app/web`, with existing dependencies:

```powershell
npm.cmd run build
npm.cmd run lint
node scripts/integration/check-template-matrix.mjs
node scripts/integration/check-message-templates.mjs
node scripts/integration/check-chat-interactions.mjs
```

The parity check expects the existing mobile source checkout alongside web. It
compiles pure native services in memory for Node; product imports are unchanged.

Start the normal Vite server, then in a second terminal at `app/web`:

```powershell
$env:GOVAI_FIXTURE_FRONTEND_URL = 'http://127.0.0.1:5173'
node scripts/integration/check-template-matrix-browser.mjs
node scripts/integration/check-chat-controls-browser.mjs
node scripts/integration/check-template-browser.mjs
```

Use the actual local HTTP server address printed by Vite for the fixture relay.
The existing Edge harness fulfills HTTPS API requests with synthetic data and
uses the local frontend relay. No real user session/backend is contacted and no
TLS certificate validation is disabled.

From `app/mobile`:

```powershell
npm.cmd run typecheck
node scripts/integration/check-template-matrix.cjs
node scripts/integration/check-message-templates.cjs
node scripts/integration/check-chat-interactions.cjs
npm.cmd run export:android
```

From `backend/pkg/chatcontract`, with the repository-compatible Go toolchain:

```powershell
go test ./...
```

### Generated browser evidence

The new browser script writes to the already ignored `app/web/node_modules/.tmp/ga304/`:

- `report.json`: executed matrix names and remaining verification items.
- `gallery-t08-1440.png`, `gallery-t08-320.png`: desktop/narrow system-state layouts.
- `multilingual-1440.png`, `multilingual-390.png`, `multilingual-320.png`: long multilingual answers.
- `source-panel-390.png`: narrow source panel with actual synthetic metadata.

Screenshots were visually inspected. They capture a viewport, not every scrolled
section. Generated files stay outside Git; scripts/fixtures reproduce them.

## Remaining acceptance and defect record

No new product defect was observed in the selected automated checks. The new
test harness was corrected for Metro's extensionless imports and native Text's
split children; those were harness issues, not product fixes. Product code did
not require modification during this verification task.

The following remain open; GA-304 should not be represented as fully release-
accepted until the relevant owners supply and verify them:

| Item | Required evidence |
| --- | --- |
| Physical Android | Agreed phone/emulator, normal/enlarged system fonts, safe areas, keyboard, scrolling, source/copy dialogs and touch targets |
| Screen-reader review | TalkBack/native modal focus plus desktop screen-reader reading order, labels and announcements |
| Human multilingual review | Sinhala/Tamil/English shaping, line breaking, translation and localized labels on actual clients |
| Approved document fixtures | Real approved RAG answers/documents with correct claim-to-source/page expectations |
| GA-289 integration | Real verified action cards, provider/link/document policy and data binding; previews remain disabled |
| Live end-to-end | Real authenticated agent replies/citations, both deployed clients and network-failure behavior |
| Design acceptance | Native editable desktop/mobile Figma deliverables and design-owner acceptance remain separate from browser previews |

Optional streaming/cancellation acceptance belongs to GA-264/GA-265. GA-263 is
excluded from the user's assigned work; this record does not claim its separate
testing/audit task has been completed.
