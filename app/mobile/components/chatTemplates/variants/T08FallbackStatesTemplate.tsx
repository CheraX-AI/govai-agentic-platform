import type { TemplateExample } from '../shared/types';
import { TemplateContent, ActionPreview, StatePreview } from '../shared/TemplatePreviewParts';
// Synthetic preview data; trusted actions require GA-289 integration.
export const example: TemplateExample = {
    id: 'T08', title: 'Card fallback states', question: 'What if information or actions are unavailable?', answer: 'Show what is unavailable without inventing details or enabling unsafe actions.', cards: [
        {
            title: 'Not verified', detail: 'No verified record is available. Confirm with the issuing department.'
        },
        {
            title: 'Map unavailable', detail: 'No provider is connected. No pin or directions are inferred.', map: true
        },
        {
            title: 'Location permission', detail: 'Location is not requested, collected or saved by this preview.', actions: ['Allow once', 'Not now']
        },
        {
            title: 'Link unavailable', detail: 'The destination has not been validated.', actions: ['Open link']
        },
        {
            title: 'Offline', detail: 'External actions remain unavailable. Existing response text remains readable.'
        },
    ]
};
export function T08FallbackStatesTemplate({ value = example }: {
    value?: TemplateExample;
}) {
    return <TemplateContent example={value}>
    {value.cards?.map((card, i) => <ActionPreview key={i} card={card}/>)}
    <StatePreview />
  </TemplateContent>;
}
