import type { TemplateExample } from '../shared/types';
import { office } from '../shared/previewData';
import { TemplateContent, ActionPreview } from '../shared/TemplatePreviewParts';
// Synthetic preview data; trusted actions require GA-289 integration.
export const example: TemplateExample = {
    id: 'T03', title: 'Office directory', question: 'Which offices are available?', answer: 'Each office needs its own validated record and source.', cards: [office, {
            ...office, title: 'Another sample office'
        }]
};
export function T03OfficeDirectoryTemplate({ value = example }: {
    value?: TemplateExample;
}) {
    return <TemplateContent example={value}>
    {value.cards?.map((card, i) => <ActionPreview key={i} card={card}/>)}
  </TemplateContent>;
}
