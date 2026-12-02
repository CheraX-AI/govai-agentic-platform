# GA-261: message-local source evidence

Implemented against the existing source contract on 30 November 2026. This change
does not alter the agent, prompts, shared schema, backend, authentication transport,
map configuration or approved T01–T08 desktop designs.

## Behavior

- Web inline citations (including bold text, headings and guidance blocks) open
  the exact numbered source returned with their message. Numeric references
  without returned evidence, including noncanonical `[01]`, stay text with an
  unavailable label. Source numbers are never renumbered or inferred.
- Mobile paragraph citations, including bold text, use wrapping 48 dp buttons.
  The existing source list and structured reference chips remain 48 dp controls.
  Native heading/table text keeps its existing rendering; associated evidence is
  still available through block chips and the message source list.
- Each source panel shows the returned title and known page, or an unavailable
  page label. Multiple sources can be selected inside that same message's panel.
- The current API has no document bytes, excerpt, section or date. The panel
  explicitly explains their absence; it does not fabricate document previews.
- URLs remain selectable text. HTTPS transport validation does not establish an
  official/approved destination. Clickable official links/PDF views require the
  GA-289 policy and data integration and are not enabled here.
- Answers without returned sources identify that evidence is unavailable.
- Native panels resolve the selected source number from current message props,
  rather than retaining an outdated source object when evidence changes.
- Web dialogs preserve keyboard containment, Escape/Close and return to the
  opening citation control. Native Modal dismissal supports Android Back and
  Close. Full native screen-reader focus behavior still needs device review.

## File connections

`ChatMessage -> MessageTemplates -> SourceEvidence` on web, and
`AiResponse -> MessageTemplateRenderer -> SourceEvidence` on mobile. The new
components live alongside the existing chat/mobile components. The renderer
owns modal and selected-source state; the evidence component displays only the
source list supplied by that renderer. No shared/global citation registry exists.

## Manual review

Web: open `/preview/chat?tools=1` on the existing Vite server, submit any sample question,
then select `[2]` for page 3, `[1]` for unavailable page data, and inspect `[99]` as
a missing reference. Switch between sources inside the panel, use Tab/Escape and
confirm focus returns to the citation. This is a synthetic development service,
not an authenticated agent request. The T01–T08 design gallery remains unchanged.

Mobile: run the existing `npm.cmd run preview:templates:dev`, open T01 and select
its synthetic `[1]`/`[2]` examples. `[99]` is unavailable. Use source selectors,
Close and Android Back. No new gallery categories or dependencies were added.

## Verification commands

From `app/web`:

```powershell
npm.cmd run build
npm.cmd run lint
node scripts/integration/check-message-templates.mjs
node scripts/integration/check-chat-api.mjs
node scripts/integration/check-conversation-id.mjs
$env:GOVAI_FIXTURE_FRONTEND_URL = 'http://127.0.0.1:5173'
node scripts/integration/check-template-browser.mjs
```

From `app/mobile`:

```powershell
npm.cmd run typecheck
node scripts/integration/check-message-templates.cjs
```

The browser check uses synthetic HTTP fixtures, not a live agent. The native
component-tree check uses a lightweight React/native stub, not a device layout
or accessibility engine. It checks source selection, known/unknown pages,
missing/noncanonical references, stale source replacement, safe URL display,
dismissal and touch-target styles. Existing client regression checks are also
run. Actual Android rendering, font-scale behavior, screen-reader navigation and
live citation production still require team/device verification. No deployed
document preview or live backend end-to-end completion is claimed.
