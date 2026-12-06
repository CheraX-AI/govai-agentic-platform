import type { TemplateExample } from '../shared/types';
import { office } from '../shared/previewData';
import { TemplateContent, ActionPreview } from '../shared/TemplatePreviewParts';
// Synthetic preview data; trusted actions require GA-289 integration.
export const example: TemplateExample = {
    id: 'T02', title: 'Office location', question: 'Where can I visit an office?', answer: 'An office card can appear when the service supplies validated information.', cards: [office]
};
export function T02OfficeLocationTemplate({ value = example }: {
    value?: TemplateExample;
}) {
    return <TemplateContent example={value}>
    {value.cards?.map((card, i) => <ActionPreview key={i} card={card}/>)}
  </TemplateContent>;
}
