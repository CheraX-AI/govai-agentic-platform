import type { TemplateExample } from '../shared/types';
import { contact } from '../shared/previewData';
import { TemplateContent, ActionPreview } from '../shared/TemplatePreviewParts';
// Synthetic preview data; trusted actions require GA-289 integration.
export const example: TemplateExample = {
    id: 'T04', title: 'Contact details', question: 'How can I contact the department?', answer: 'Contact details and their actions require verified records from GA-289.', cards: [contact]
};
export function T04ContactDetailsTemplate({ value = example }: {
    value?: TemplateExample;
}) {
    return <TemplateContent example={value}>
    {value.cards?.map((card, i) => <ActionPreview key={i} card={card}/>)}
  </TemplateContent>;
}
