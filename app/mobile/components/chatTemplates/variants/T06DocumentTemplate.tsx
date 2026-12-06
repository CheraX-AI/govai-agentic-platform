import type { TemplateExample } from '../shared/types';
import { document } from '../shared/previewData';
import { TemplateContent, ActionPreview } from '../shared/TemplatePreviewParts';
// Synthetic preview data; trusted actions require GA-289 integration.
export const example: TemplateExample = {
    id: 'T06', title: 'Form / PDF document', question: 'Which form do I need?', answer: 'The service must supply a verified document reference before View or Download is enabled.', cards: [document]
};
export function T06DocumentTemplate({ value = example }: {
    value?: TemplateExample;
}) {
    return <TemplateContent example={value}>
    {value.cards?.map((card, i) => <ActionPreview key={i} card={card}/>)}
  </TemplateContent>;
}
