# Mobile component guide

Components are grouped by purpose. Screens/routes stay in their existing page folders.

| Folder | Purpose |
| --- | --- |
| [auth/](auth/) | Account-created and email-check content |
| [chat/](chat/) | Conversation, message input, source evidence and live renderer |
| [chatTemplates/](chatTemplates/) | T01–T08 named template variants, registry and shared preview parts |
| [profile/](profile/) | Personal information form, fields and photo |
| [onboarding/](onboarding/) | Onboarding progress |
| [layout/](layout/) | Shared screen container |

## Chat template folders

- `chatTemplates/variants/`: the eight named T01–T08 component files.
- `chatTemplates/shared/`: common preview pieces and styles/types where needed.
- `chatTemplates/registry.ts`: stable template IDs and component references.
- Web only: `chatTemplates/gallery/` contains the development-only gallery,
  its selector, sample metadata and styles.

Live answer rendering remains under `chat/`. Preview templates do not enable
external actions or change agent prompts. Read `chatTemplates/README.md` for the
file-to-ID mapping. Import the specific file from its feature folder; do not add
compatibility copies to the root component directory.
