# GA-262: chat controls and response states

Implementation record: 30 November 2026. Changes are limited to existing web and
mobile chat clients, synthetic previews, tests and this record. No prompt, agent,
backend, dependency, map environment or saved-history feature was changed.

## What changed

- Both API clients identify an otherwise well-formed blank answer as an empty
  response error. It is not accepted as a successful grounded reply. Invalid
  base/source/conversation data still fails the existing contract checks.
- Web `useConversation` exposes `empty` separately from `success`, keeps the
  unanswered citizen turn for explicit retry, and clears an old retry if a new
  draft fails validation. Its existing synchronous active-request guard, reset,
  cancellation and conversation-ID tracking are preserved.
- Web loading now has a decorative typing indicator with reduced-motion support
  and a readable live status. Retry explains that it resends the question and
  the previous backend request may have been processed. No automatic retry was
  introduced. Successful answers do not get a retry control.
- Mobile loading uses the existing native activity indicator. Errors display
  their safe client message inside the conversation instead of a generic error
  plus duplicate composer error. Blank responses show the empty-response message.
- Mobile does not retry validation/session/permission failures (400, 401, 403,
  413). An Edit question control returns the failed prompt to the draft and
  removes only its unanswered local citizen turn. Earlier messages remain.
  This local edit does not roll back or delete anything on the backend.
- Mobile authenticated Send/draft labels describe real GovAI chat instead of a
  local demo. Empty drafts cannot be sent. A failed prompt must be retried or
  edited before a new send. Existing New chat clears in-memory messages and IDs,
  aborts the client wait and prevents old replies from appearing in a new chat.
- `responseCopyText` in each client's existing `messageTemplates.ts` includes
  the answer, validated structured content, item/block citations and source
  labels. Tables retain Markdown structure. Unknown blocks are never copied as
  trusted structured guidance. Web clipboard and selectable fallback remain;
  native uses the existing Select to copy panel without a new dependency.

## Existing behavior retained and verified

The web and native request guards block rapid duplicate submissions and retries.
Retry resends the existing citizen turn, not a second visible question. No retry
is available for an already successful turn. The backend does not provide a
new idempotency guarantee; an explicit retry can repeat remote processing.

Existing auto-scroll logic respects manual reading when a response arrives.
The Latest message/Jump to latest controls restore following only when selected.
Sending your own web message still reveals that outgoing message. Native scroll
intent snapshots and stale-layout guards are retained, not replaced with a
scroll-to-bottom-on-every-update effect. No conversation-history navigation,
booking, payment or application-submission action was added.

Existing Cancel request is unchanged. Client abort/reset does not establish
remote agent cancellation. Streaming and backend stop propagation remain separate
GA-264/GA-265 stretch work.

## File connections

Web: `ChatComposer -> useConversation -> chatApi`, then `ConversationView ->
ChatMessage -> MessageTemplates -> responseCopyText`. Status presentation stays
in ConversationView/chat.css. Development `ChatPreview` adds an Empty response
choice to its existing success/error fixture selector.

Mobile: `ChatComposer -> ChatHomeContent -> onSendChat`, then `ChatConversation ->
AiResponse -> MessageTemplateRenderer -> responseCopyText`. Request ownership,
retry/edit and New chat remain in ChatHomeContent. ChatConversation owns reader
scroll intent and status controls. No new feature folder structure is introduced.

## Review

Web: open `/preview/chat?tools=1` on the Vite server. Send a question, check pending and
copy, choose Synthetic error/empty response, send another question, then select
Synthetic reply and Retry response. Scroll upward while a reply is pending and
verify the viewport stays there; use Latest message to jump. New chat during a
request must leave no late answer behind. No backend/authentication is mounted
by this explicit development preview.

Mobile: the existing Chat Home development preview has Simulate next response
error. Send, retry/edit and New chat can be checked there. Authenticated empty and
HTTP-error scenarios are covered by injected tests; physical-device integration
needs a controlled backend fixture. The T01–T08 gallery is a renderer preview,
not a working conversation composer.

## Verification

From `app/web`:

```powershell
npm.cmd run build
npm.cmd run lint
node scripts/integration/check-chat-interactions.mjs
$env:GOVAI_FIXTURE_FRONTEND_URL = 'http://127.0.0.1:5173'
node scripts/integration/check-chat-controls-browser.mjs
node scripts/integration/check-template-browser.mjs
```

From `app/mobile`:

```powershell
npm.cmd run typecheck
node scripts/integration/check-chat-interactions.cjs
node scripts/integration/check-message-templates.cjs
npm.cmd run export:android
```

The hook-state tests exercise real client functions with synthetic async
services. Native scrolling uses event/geometry simulation and stub native nodes;
it is not a device layout or screen-reader test. Web browser checks exercise real
DOM controls at desktop/narrow widths with synthetic preview responses. Existing
web API/template/citation regressions and native session/profile/registration/chat
regressions are also run. Android export is a bundle check, not an APK build.

Physical Android behavior, enlarged-system-text rendering, screen-reader focus,
clipboard system menus and live backend end-to-end behavior still need device/
team verification. No cloud push, Git commit or backend deployment is included.
