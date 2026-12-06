import type { TemplateExample } from '../shared/types';
import { website } from '../shared/previewData';
import { TemplateContent, ActionPreview } from '../shared/TemplatePreviewParts';
// Synthetic preview data; trusted actions require GA-289 integration.
export const example: TemplateExample = {
    id: 'T05', title: 'Official website', question: 'Where is the official website?', answer: 'An official link will be actionable only after destination validation is integrated.', cards: [website]
};
export function T05OfficialWebsiteTemplate({ value = example }: {
    value?: TemplateExample;
}) {
    return <TemplateContent example={value}>
    {value.cards?.map((card, i) => <ActionPreview key={i} card={card}/>)}
  </TemplateContent>;
}
