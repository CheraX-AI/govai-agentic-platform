import type { TemplateExample } from '../shared/types';
import { procedure } from '../shared/previewData';
import { TemplateContent } from '../shared/TemplatePreviewParts';
// Synthetic preview data; trusted actions require GA-289 integration.
export const example: TemplateExample = {
    id: 'T01', title: 'Step-by-step guide', question: 'How can I prepare my application?', answer: 'Prepare your details, review the guidance and confirm the next step.', presentation: {
        version: 1, blocks: [{
                id: 'citation-example', type: 'text', markdown: '**Source without a page [1]**. Source with a page [2]. Missing reference [99]. Synthetic citation examples only.'
            }, ...procedure.blocks]
    }, followUps: ['Show required documents', 'Explain the steps']
};
export function T01StepByStepTemplate({ value = example }: {
    value?: TemplateExample;
}) {
    return <TemplateContent example={value}>
  </TemplateContent>;
}
