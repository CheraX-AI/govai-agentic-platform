# GA-301 and GA-303 mobile message templates

Implementation record: 30 November 2026. Scope approved by the user: mobile
template gallery, reusable renderer and supported chat integration. No web,
backend, prompt, map provider or environment configuration is changed.

## What is implemented

- `services/messageTemplates.ts`: version-1 presentation types, whole-extension
  validation/fallback, message-local evidence references and a bounded Markdown
  subset. It follows GA-302 shape, Unicode/size and ownership-of-source rules.
- `components/MessageTemplateRenderer.tsx`: native paragraphs, headings, bold,
  ordered/unordered list text, horizontal tables, numbered procedure, read-only
  checklist, warning/info notice and FAQ. It uses the existing Inter, Yaldevi
  Sinhala and Noto Sans Tamil fonts. Unknown Markdown remains literal text.
- Source buttons open only the chosen message's returned title, optional page
  and optional URL text. Missing page data is stated explicitly; no excerpt,
  date, official badge or evidence is invented. GA-261 adds wrapping 48 dp
  paragraph citation buttons, including bold citations, source switching and
  unavailable-reference labels. The source list retains 48 dp touch targets.
  See [GA-261 evidence details](../web/ga261-citations-status.md) for current
  contract limits, review steps and remaining device checks.
- “Select to copy” opens selectable answer/source text. Long-press and use the
  platform Select all/Copy menu. No clipboard dependency or automatic clipboard
  access is added. This is not a one-tap clipboard operation.
- Native `chatApi.ts` validates the optional presentation and passes it through
  `ChatHomeContent` and `chatDemo` message types to `ChatMessage`. Existing bearer
  transport, session protection and conversation-ID semantics remain in place.
  Missing/invalid extensions retain the complete answer and sources. There is
  no direct client access to agent/RAG services.
- `pages/MessageTemplatesPreviewScreen.tsx` and
  `services/templatePreviewData.ts`: development-only gallery containing only the eight T01–T08 categories.
  C01–C08 and the extra gallery entries were removed at the user’s request.
  Supported checklist/table/FAQ, multilingual and fallback rendering remains
  in the reusable renderer and contract tests. The same renderer is used in the live chat and gallery.
- `App.tsx` conditionally requires the gallery under `__DEV__` and its explicit
  preview flag; native session loading is disabled while this gallery is open.
  Existing fonts/assets and normal authentication/navigation remain reused.

The gallery is a review tool with template selection and Previous/Next controls;
its chrome identifies the gallery rather than pretending to be an authenticated
conversation. Long content scrolls within the screen; header and bottom controls
remain outside the conversation scroll. There is no artificial phone frame in
the native app. Initial standalone T01/C02 images are visual references, not
screenshots of the native implementation. Remaining layouts need device review.

## Retained reference categories and their limits

| Category | Implemented gallery presentation | Live boundary |
| --- | --- | --- |
| T01 | Numbered procedure | Receives the approved `procedure` block |
| T02 | Office/map placeholder | No map, location permission, coordinates or directions call |
| T03 | Separate office cards | No extraction, directory lookup or distance sorting |
| T04 | Contact rows and disabled controls | No phone/email record binding or external actions |
| T05 | Official-site placeholder | No unvalidated navigation or official badge |
| T06 | Form/PDF placeholder | No document download/view/submission |
| T07 | Combined steps and action placeholders | Only supported display blocks can render in live messages |
| T08 | Unverified, unavailable map, permission, blocked-link and offline examples | No location collection; external controls stay disabled |

The current shared schema supports six display types. The pack's capabilities,
question, eligibility-result, office/contact/link/document types are not quietly
added to the live contract. They are gallery-only visual compositions until
approved schema and backend support exist. GA-289 owns external action/data
binding and validation. Notify the user before any future map provider or
environment-variable setup. This implementation needs none.

Gallery text is synthetic and does not reproduce unverified government fees,
eligibility thresholds, addresses or contact details as live facts. It preserves
the pack's presentation categories, not a claim that the sample handbook has
been verified. T01 uses a clearly synthetic source to exercise the source
panel. Translation labels require language-owner review.

## Security and accessibility behavior

No HTML renderer, WebView, script evaluation or arbitrary component dispatch is
used. HTML-looking strings remain native text. Markdown URLs are readable text,
never activated. Source URLs also remain text pending the joint destination
policy with GA-289. This means inline-link navigation is intentionally not yet
implemented. Unknown/invalid action blocks fall back to the answer.

The parser bounds blocks, list/table dimensions and field lengths; IDs are unique
in their scope, references must resolve within the reply and notice dates must
be real calendar dates. Source metadata cannot be supplied by a block. Existing
response-body limits remain enforced by the transport.

Controls use accessible labels/state and 48 dp minimum targets. Native text
selection, wrapping, horizontal table scrolling, safe areas and system font
scaling are retained. Gallery actions are visibly disabled, not hidden network
operations. Actual TalkBack focus, native selection, glyph shaping, large text,
short landscape screens and modal dismissal require device verification.

## Review on Android

From `app/mobile`:

```powershell
npm.cmd run preview:templates:dev
```

Scan the terminal QR code with Expo Go on the same reachable network. Select a
template using the top row or Previous/Next. Only T01–T08 are shown. Scroll long
messages and open a source in T01; close it with the button or Android Back, and
try Select to copy. T08 includes local loading/empty/error/retry state examples. External actions are disabled.

Optional port: `npm.cmd run preview:templates:dev -- --port 8082`.
The launcher sets the existing development flags in its own process only and
does not edit `.env` files. Exit returns to the normal app startup flow.

## Checks and remaining work

```powershell
npm.cmd run typecheck
node scripts/integration/check-message-templates.cjs
npm.cmd run export:android
```

The new tests consume a copy of the GA-302 fixture. They check all six block
types, legacy/invalid fallback, Unicode limits, malicious extra fields, broken
source references, native transport and the eight retained T01–T08 gallery entries. Component tests
use an in-memory React/native element tree and state harness; they are not a
device rendering or accessibility-engine test. Keep the shared fixture aligned
when GA-302 changes. Existing six mobile regression scripts also pass.

Android export is a JavaScript bundle, not an APK. The release bundle is checked
for gallery fixture markers to verify the dev-only route is excluded. No Expo
SDK upgrade or new dependency is installed. The prior Expo patch recommendation
is separate work.

Still required: physical-phone or emulator visual/accessibility verification,
translation review, live authenticated structured-response tests, approved source
metadata from the agent and GA-289 action integration. Current agent responses
can remain plain text; no prompt or agent generation change was authorized.
Separate editable approved Figma frames remain outstanding for GA-301; an Expo
gallery does not complete that Figma acceptance criterion. Streaming and Stop
remain separate stretch tasks.

GA-262 follow-up: [chat controls, structured copy and verification](../web/ga262-chat-controls-status.md)
records empty/error states, duplicate prevention, retry/edit behavior and the
existing New chat and manual-reading scroll checks.

GA-304 verification: [coverage, reproducible commands and outstanding acceptance](ga304-template-verification.md).

GA-264: see [optional streaming implementation and verification](ga264-streaming-status.md).

GA-265: see [Stop response and cancellation verification](ga265-cancellation-status.md).
