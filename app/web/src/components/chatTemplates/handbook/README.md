# Handbook-style template components

These data-driven T02–T06 UI components are preserved from the local template
verification work. Each accepts typed data through props (`types.ts`); they do not
contain the dummy agent, hardcoded handbook records, API keys, sample retrieval,
model calls or localhost proxy wiring.

- T02HandbookOfficeCard.tsx: address-only office card.
- T03HandbookOfficeDirectory.tsx: multiple office cards.
- T04HandbookContactCard.tsx: contact rows.
- T05HandbookWebsiteCards.tsx: website cards.
- T06HandbookDocumentCards.tsx: PDF/form cards.

The original eight reviewed templates remain in ../variants and the gallery still
uses ../registry.ts. These additional components are preserved for future binding;
they are not automatically selected by the production agent or gallery. The shared
safe renderer and its existing validated API remain unchanged by this folder.

Controls remain disabled until approved action integration is implemented. Supply
validated, authorized data before future binding; these TypeScript types alone are
not runtime validation. No actual maps, calling, mail or downloads are performed.
