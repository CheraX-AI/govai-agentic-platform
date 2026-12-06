import type { TemplateExample } from '../shared/types';
import { procedure, office, website, document } from '../shared/previewData';
import { TemplateContent, ActionPreview } from '../shared/TemplatePreviewParts';
// Synthetic preview data; trusted actions require GA-289 integration.
export const example: TemplateExample = {
    id: 'T07', title: 'Combined service answer', question: 'How can I use this service?', answer: 'Read the guidance, prepare the required documents and follow the official instructions.', presentation: procedure, cards: [website, document, office]
};
export function T07CombinedServiceTemplate({ value = example }: {
    value?: TemplateExample;
}) {
    return <TemplateContent example={value}>
    {value.cards?.map((card, i) => <ActionPreview key={i} card={card}/>)}
  </TemplateContent>;
}
