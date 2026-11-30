import type { MessagePresentation } from './messageTemplates';

export type PreviewCard = { title: string; detail: string; actions?: string[]; map?: boolean };
export type TemplateExample = { id: string; title: string; question: string; answer: string; presentation?: MessagePresentation; cards?: PreviewCard[]; followUps?: string[] };
const procedure: MessagePresentation = { version: 1, blocks: [{ id: 'steps', type: 'procedure', title: 'Step-by-step guide', steps: [
  { id: 'prepare', title: 'Get your details ready', detail: 'Collect only the documents listed in the approved guidance for your service.' },
  { id: 'review', title: 'Review the application', detail: 'Check the information against the issuing department’s guidance.' },
  { id: 'confirm', title: 'Confirm the next step', detail: 'Follow the department’s published instructions. This sample does not submit an application.' },
] }] };
const office: PreviewCard = { title: 'Sample government office', detail: 'Address and opening hours appear here when verified data is supplied.', map: true, actions: ['Directions', 'Copy address'] };
const contact: PreviewCard = { title: 'Department contact', detail: 'Phone: not supplied\nEmail: not supplied', actions: ['Call', 'Email', 'Copy'] };
const website: PreviewCard = { title: 'Official service website', detail: 'The validated department domain will appear here.', actions: ['Open official website'] };
const document: PreviewCard = { title: 'Service application form', detail: 'Document code · PDF · Language — unavailable in this fixture', actions: ['View', 'Download'] };
export const templateExamples: TemplateExample[] = [
  { id: 'T01', title: 'Step-by-step guide', question: 'How can I prepare my application?', answer: 'Prepare your details, review the guidance and confirm the next step.', presentation: { version: 1, blocks: [{ id: 'citation-example', type: 'text', markdown: '**Source without a page [1]**. Source with a page [2]. Missing reference [99]. Synthetic citation examples only.' }, ...procedure.blocks] }, followUps: ['Show required documents', 'Explain the steps'] },
  { id: 'T02', title: 'Office location', question: 'Where can I visit an office?', answer: 'An office card can appear when the service supplies validated information.', cards: [office] },
  { id: 'T03', title: 'Office directory', question: 'Which offices are available?', answer: 'Each office needs its own validated record and source.', cards: [office, { ...office, title: 'Another sample office' }] },
  { id: 'T04', title: 'Contact details', question: 'How can I contact the department?', answer: 'Contact details and their actions require verified records from GA-289.', cards: [contact] },
  { id: 'T05', title: 'Official website', question: 'Where is the official website?', answer: 'An official link will be actionable only after destination validation is integrated.', cards: [website] },
  { id: 'T06', title: 'Form / PDF document', question: 'Which form do I need?', answer: 'The service must supply a verified document reference before View or Download is enabled.', cards: [document] },
  { id: 'T07', title: 'Combined service answer', question: 'How can I use this service?', answer: 'Read the guidance, prepare the required documents and follow the official instructions.', presentation: procedure, cards: [website, document, office] },
  { id: 'T08', title: 'Card fallback states', question: 'What if information or actions are unavailable?', answer: 'Show what is unavailable without inventing details or enabling unsafe actions.', cards: [
    { title: 'Not verified', detail: 'No verified record is available. Confirm with the issuing department.' },
    { title: 'Map unavailable', detail: 'No provider is connected. No pin or directions are inferred.', map: true },
    { title: 'Location permission', detail: 'Location is not requested, collected or saved by this preview.', actions: ['Allow once', 'Not now'] },
    { title: 'Link unavailable', detail: 'The destination has not been validated.', actions: ['Open link'] },
    { title: 'Offline', detail: 'External actions remain unavailable. Existing response text remains readable.' },
  ] },
];
