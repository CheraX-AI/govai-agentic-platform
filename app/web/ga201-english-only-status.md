# GA-201 English-only presentation

On 1 December 2026, the user limited this change to work added on 30 November
and 1 December. Earlier profile, registration, onboarding, shared assets and
the 28 November shared response contract are unchanged.

- Web templates and partial responses use Inter, without template-specific
  Sinhala/Tamil font declarations or the four web font/license assets added
  on 30 November.
- Mobile templates, partial responses and source panels use Inter directly.
  Automatic Sinhala/Tamil script detection and font selection are removed.
- Recent template/streaming previews and fixtures use English examples.
  Long-answer, table overflow, citation, safe fallback and UTF-8 bounds coverage
  remain. Generic Unicode validation is unchanged; it is not a translation feature.
- Existing Sinhala/Tamil profile fields, onboarding text and shared mobile font
  loading are untouched. No agent prompts, API fields or database data changed.

This controls presentation/examples, not translation or filtering of a backend
answer. The renderer faithfully displays returned answer/source text; it does
not silently remove content or invent an English translation. No prompt change
was authorized or made. Older verification documents retain historical results
with a current-scope notice.
