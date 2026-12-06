# GA-201: Component and T01–T08 folder organization

Updated: 5 December 2026. Branch: `feature/GA-201-structured-ai-chat-templates`.

## Final folder structure

Web component root: `app/web/src/components/`.
Existing `auth`, `chat`, `layout`, `notifications` and `profile` feature folders
remain. General branding, controls, fields, icons, status and scroll components
are grouped in `ui/`.

Mobile component root: `app/mobile/components/`.
Previously mixed root files are grouped into `auth`, `chat`, `profile`,
`onboarding` and `layout`. Existing screens stay in `pages/`.

Both clients have `components/chatTemplates/` with:

- `variants/`: T01StepByStepTemplate, T02OfficeLocationTemplate,
  T03OfficeDirectoryTemplate, T04ContactDetailsTemplate,
  T05OfficialWebsiteTemplate, T06DocumentTemplate,
  T07CombinedServiceTemplate and T08FallbackStatesTemplate (`.tsx`).
- `shared/`: reusable static preview pieces; mobile also has preview styles,
  data and types.
- `registry.ts`: the eight stable IDs and component references.
- `README.md`: editing guide, ID-to-file map, boundaries and check commands.
- Web `gallery/`: TemplateGallery, ChatTemplatePreview, examples and gallery CSS.

Each component root has a README explaining its feature folders. Imports,
lazy-loading references and test fixture paths were updated. Old web template
modules under `dev/` were removed. The mobile service example-data path remains
a compatibility export. No duplicate implementations were retained.

## Behaviour and boundaries

This is a file-organization refactor. Production rendering, authentication,
profile fields, source controls, permissions, older language features and agent
prompts were not redesigned. Existing English preview content is unchanged.
The source-backed live action integration remains future GA-289 work; preview
map/contact/document actions remain disabled. Development route guards remain.
The registry is a frontend lookup, not a new server API or agent import mechanism.

## Verification

- All eight web markup snapshots, mobile expanded stub trees and sample payloads
  match the baseline taken before reorganization exactly.
- Web production build and lint passed without warnings; production asset hashes
  matched the pre-move build. Template validation checks passed.
- Dedicated gallery browser check passed 40 selections over 1440x900, 1024x768,
  768x900, 390x600 and 320x568. No page overflow, runtime exceptions or API calls;
  actions stayed disabled. Screenshots: ignored `node_modules/.tmp/template-gallery`.
- Combined web chat/profile browser checks passed login/tab ownership, profile
  read-only fields and CSRF save, notification routes, structured JSON fallback,
  desktop/390px chat and all eight gallery variants. APIs were synthetic.
- Mobile TypeScript, template, 13-fixture/gallery matrix, profile, chat interaction
  and registration/recovery UI checks passed. These use component/hook simulation.
- Android Metro bundle export passed. This is not an APK or physical-phone test.
- Physical Android/iOS and screen-reader testing were not performed.

No dependencies installed; no provider accounts, environment variables, backend
or prompt changes. Changes remain uncommitted and unpushed.

## Preserved work

The unfinished GA-290 research document is in the named Git stash
`GA-290 research preserved while organizing GA-201 templates`. Keep it for
restoration on the GA-289 branch when that task resumes.

Suggested commit: `GA-201: Organize chat templates and components by feature`.
