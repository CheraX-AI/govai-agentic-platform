# GA-304 mobile verification

> Current scope (1 December 2026): recent chat rendering and test examples are English-only. Earlier multilingual verification below is historical and no longer describes the current template fonts or fixtures. See [English-only scope](../web/ga201-english-only-status.md).

Run date: 1 December 2026 (Asia/Colombo). Test additions only; no mobile screen,
font, prompt, backend, dependency or environment change.

- `scripts/integration/template-matrix.fixture.json`: 13 synthetic core,
  multilingual, security, legacy, malformed and unsupported-action examples.
- `scripts/integration/check-template-matrix.cjs`: native renderer component-tree
  checks, all eight gallery trees, uncapped/non-truncated text, font selection,
  named source/copy controls with 48 dp minimum height styles, and a trusted
  disabled action-slot placeholder. It uses stubs, not a native layout engine.
- Existing template/citation, chat-control, session, profile and registration
  tests pass, as do TypeScript checking and Android bundle export.
- The web parity script compares the same cases against web and checks the
  existing shared Go fixture. See the [consolidated verification record](../web/ga304-template-verification.md)
  for commands, browser screenshots, coverage and outstanding acceptance.

Run at `app/mobile`:

```powershell
npm.cmd run typecheck
node scripts/integration/check-template-matrix.cjs
node scripts/integration/check-message-templates.cjs
node scripts/integration/check-chat-interactions.cjs
npm.cmd run export:android
```

Physical Android rendering, enlarged system text, native touch rectangles,
safe-area/keyboard behavior, TalkBack/modal focus, actual clipboard menus and
human Sinhala/Tamil shaping/translation review remain unverified. Export does
not produce an APK. Approved RAG document fixtures and live GA-289/backend
integration are still required for full release acceptance.
