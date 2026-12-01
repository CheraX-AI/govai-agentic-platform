# GA-260 web message templates and reviewed T01–T08 designs

Implementation record: 30 November 2026. Web-only change using the existing
application structure and dependencies. Prompts, agent code, backend code, mobile,
authentication architecture and map environment settings are unchanged.

## What is connected

The existing protected `/app/chat` now renders legacy answers with a bounded
Markdown subset and optional validated GA-302 version-1 presentation blocks.
Supported blocks: text, procedure, checklist, table, notice and FAQ. Live source
panels resolve only source IDs returned with that message; no sources or review
dates are inferred. Missing page information is explicitly unavailable.

`/preview/templates` is a development-only visual review route for the T01–T08
desktop samples approved by the user. It shows one design at a time using a
selector and Previous/Next arrows, with the existing branding and sidebar. The
scrolling content includes the composer and keeps the header/sidebar visible.
It does not mount authentication, call the agent or save data.

| Template | Reviewed visual variant |
| --- | --- |
| T01 | Four-step procedure, summary badges, source line and follow-up chips |
| T02 | Illustrated map, office address, hours, directions/copy and contacts |
| T03 | Location permission prompt and three regional office cards |
| T04 | Call centre, registration unit, email and international contacts |
| T05 | Two official website card variants |
| T06 | Two form/PDF cards, metadata badges and View/Download states |
| T07 | Procedure, registration link and paired form/office cards |
| T08 | Unverified record, unavailable map, optional permission, blocked link, loading and copied toast |

Gallery text, contact details, handbook labels, dates and verification badges are
copied from the supplied design samples solely for visual review. They have not
been independently verified. A visible review note identifies this on every
screen. The illustrated map is not a real map or verified pin. All sample action
buttons are disabled. The copied toast and permission prompt are static variants;
they do not copy a number or request location.

## Architecture and file connections

1. `src/services/chatApi.ts` retains cookie/CSRF security, question limits and
   conversation-ID validation. It reads at most 64 KiB before decoding a reply
   and validates optional presentation with `messageTemplates.ts`.
2. `src/services/messageTemplates.ts` implements the shared GA-302 block limits,
   IDs, dates, dimensions, allowed fields, Unicode bounds and source references.
   Keep it aligned with mobile and the shared Go schema. Both consume the same
   synthetic contract fixture in their tests.
3. `src/chat/types.ts` and `src/chat/useConversation.ts` carry presentation with
   its own message. Existing send, retry, session and conversation behavior stays
   in the existing hook.
4. `src/components/chat/ChatMessage.tsx` connects AI messages to the reusable
   `MessageTemplates.tsx`; citizen messages retain their existing bubble.
5. `src/styles/messageTemplates.css` provides the approved grey panel, white
   cards, maroon numbered rail, responsive tables and source dialog. Existing
   English Inter typography is used; template-specific Sinhala/Tamil fonts were removed on 1 December.
6. `src/App.tsx` lazily includes `src/dev/TemplateGallery.tsx` only in development.
   `templatePreviewData.ts` defines the eight choices. `TemplateDesignCards.tsx`
   contains static JSX visual fixtures, not backend content or runtime HTML.
   `templateDesignCards.css` is scoped to the gallery; `templateGallery.css`
   handles its shell and responsive rules. Existing header/branding/sidebar
   primitives are reused without changing their application behavior.

## Safety and fallback

Service text is rendered as escaped React text. No HTML injection, WebView,
evaluation, arbitrary event handler or LLM-generated executable component exists.
Markdown supports headings, paragraphs, bold, lists and horizontally scrollable
tables. Unsupported syntax stays readable. Inline URLs remain text pending
GA-289 destination validation; clickable inline-link acceptance remains pending.

An absent, invalid or unsupported presentation falls back to the original answer.
An invalid base reply or an overall oversized body is still a response error.
Source controls resolve within their message, with actual title/page and optional
URL as text. No PDF bytes, excerpts, date metadata or official badge is invented
in the live renderer. A native dialog contains keyboard focus; Close/Escape
returns focus to its trigger. Copy response includes answer, structured content
and sources. If clipboard access fails, a selectable-text dialog is provided;
failure is not announced as successful copying.

Office, contact, website and document blocks are not part of the approved public
GA-302 core schema yet. Their T02–T07 compositions are isolated visual fixtures.
GA-289 must supply approved records, action validation and a coordinated additive
contract before live directions, phone/email, official-link or PDF actions can
be enabled. Unknown action types currently take the safe legacy fallback. Notify
the user before map provider/API key/environment setup; none is required here.

No agent output or prompt was changed to produce structured answers. The current
agent may continue returning legacy text. Live structured examples are exercised
with synthetic API fixtures, not claimed as a deployed agent integration.

## Review locally

From `app/web`:

```powershell
npm.cmd run dev
```

Open the Vite address with `/preview/templates`, normally
`http://localhost:5173/preview/templates` without local TLS certificates. Choose
T01–T08 one by one and scroll the conversation to inspect all content.
No login/backend is required for this route. `/app/chat` remains protected.
Production builds omit gallery code/data and show the unavailable page at the
preview route. The gallery is not an editable Figma deliverable; GA-300 approval
of native Figma components remains a separate team requirement.

## Reproducible verification

```powershell
npm.cmd run build
npm.cmd run lint
node scripts/integration/check-message-templates.mjs
node scripts/integration/check-chat-api.mjs
node scripts/integration/check-conversation-id.mjs
```

For browser checks, start a dedicated loopback development server on port 5178:

```powershell
npm.cmd run dev -- --host 127.0.0.1 --port 5178 --strictPort
```

In another terminal at `app/web`:

```powershell
$env:GOVAI_FIXTURE_FRONTEND_URL = 'http://127.0.0.1:5178'
node scripts/integration/check-template-browser.mjs
```

The existing Edge browser harness fulfills frontend/API requests with local
synthetic fixtures. No TLS certificate checks are disabled. Checks cover eight
gallery variants, asset loading, disabled external actions, six T08 states,
1440/1024/768/390 px overflow, live six-block rendering, inert HTML/unsafe URLs,
per-message citations, keyboard focus/Escape, legacy fallback, denied clipboard,
narrow table scrolling and English Inter font loading. Production JavaScript is
checked for absence of gallery fixture markers. Existing chat, conversation-ID,
auth, profile, recovery and reset API checks are also run.

These checks are not a full screen-reader audit, a translation/glyph-shaping
review or live backend end-to-end evidence. Streaming, remote cancellation,
connected GA-289 actions and native editable Figma frames are not completed by
this web change.

GA-261 follow-up: [citation/evidence behavior and verification](ga261-citations-status.md)
adds source switching, unavailable reference labels and synthetic citation review
examples without changing the T01–T08 design gallery.

GA-262 follow-up: [chat controls, structured copy and verification](ga262-chat-controls-status.md)
records empty/error states, duplicate prevention, retry/edit behavior and the
existing New chat and manual-reading scroll checks.

GA-304 verification: [coverage, reproducible commands and outstanding acceptance](ga304-template-verification.md).

GA-264: see [optional streaming implementation and verification](ga264-streaming-status.md).

GA-265: see [Stop response and cancellation verification](ga265-cancellation-status.md).
