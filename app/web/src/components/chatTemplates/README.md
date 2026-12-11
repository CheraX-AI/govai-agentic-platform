# GovAI T01–T08 chat templates (web)

Each template has its own named component file in `variants/`. Edit that file to change its
layout/content; shared preview pieces live in `shared/`. These are the existing
reviewed **visual preview templates**, reorganized without enabling live actions.
They are not agent prompt templates or verified government records.

| Stable ID | File / exported component | Purpose |
| --- | --- | --- |
| T01 | [T01StepByStepTemplate.tsx](variants/T01StepByStepTemplate.tsx) | Step-by-step guide |
| T02 | [T02OfficeLocationTemplate.tsx](variants/T02OfficeLocationTemplate.tsx) | Office location |
| T03 | [T03OfficeDirectoryTemplate.tsx](variants/T03OfficeDirectoryTemplate.tsx) | Office directory |
| T04 | [T04ContactDetailsTemplate.tsx](variants/T04ContactDetailsTemplate.tsx) | Phone and email contacts |
| T05 | [T05OfficialWebsiteTemplate.tsx](variants/T05OfficialWebsiteTemplate.tsx) | Official website links |
| T06 | [T06DocumentTemplate.tsx](variants/T06DocumentTemplate.tsx) | Forms and PDF documents |
| T07 | [T07CombinedServiceTemplate.tsx](variants/T07CombinedServiceTemplate.tsx) | Combined service answer |
| T08 | [T08FallbackStatesTemplate.tsx](variants/T08FallbackStatesTemplate.tsx) | Fallback and system states |

## Finding and selecting a template

`registry.ts` explicitly lists all eight IDs and their component references in T01–T08 order.
The gallery imports this registry; each component file is a real implementation,
not a second unused copy. Use the matching filename on both clients when handing
off to another developer. The ID is stable even if files are reorganized later.

Agent handoff: refer to a stable ID such as `T02`, not an absolute filename,
JavaScript import path or executable component string. This registry is a frontend
lookup, not a new API field. GA-302's existing validated presentation contract is
unchanged. Live agent template selection and GA-289 record/action binding still
require their approved backend/contract integration. Never dynamically import a
filename returned by an LLM.

## Editing guide

- Layout: one of the eight `.tsx` files in `variants/`.
- Shared static icons/cards: `shared/TemplatePreviewParts.tsx`.
- Existing scoped styling: `gallery/chatTemplates.css`; imported by the development gallery only.
- Sample questions/titles: `gallery/examples.ts`.
- Gallery/navigation shell: `gallery/TemplateGallery.tsx`; its route is still development-only.
- The old template modules in `dev/` were removed; imports now point here.
- Production reusable block renderer remains `../chat/MessageTemplates.tsx` with the shared parser in `app/shared/chat/messageTemplates.ts`.

Run from `app/web`:

```powershell
npm.cmd run build
npm.cmd run lint
node --experimental-strip-types scripts/integration/check-message-templates.mjs
node --experimental-strip-types scripts/integration/check-template-matrix.mjs
# With the local Vite server running:
$env:GOVAI_FIXTURE_FRONTEND_URL = "http://localhost:5173"
node --experimental-strip-types scripts/integration/check-template-gallery-browser.mjs
```

## Boundaries

Keep action buttons disabled until GA-289 supplies verified records and safe
callbacks. Keep raw HTML execution disabled. No live maps, calls, email sending,
PDF fetching, prompts, permissions or language features are added by this move.
Production renderer imports must not pull sample facts or preview fixtures into
live answers. Existing development-route guards stay at the gallery entry point.

## Preserved data-driven UI

The additional T02-T06 card components are in handbook/ (see handbook/README.md). They accept typed props for future integration; their former local demo agent, fixture data and request wiring have been removed. The original variants/ registry and gallery remain intact.
