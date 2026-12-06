import type { MessagePresentation } from '../../../services/messageTemplates';
import type { PreviewCard } from './types';

// Synthetic examples only; no approved action records.
export const procedure: MessagePresentation = { version: 1, blocks: [{ id: 'steps', type: 'procedure', title: 'Step-by-step guide', steps: [
  { id: 'prepare', title: 'Get your details ready', detail: 'Collect only the documents listed in the approved guidance for your service.' },
  { id: 'review', title: 'Review the application', detail: 'Check the information against the issuing department’s guidance.' },
  { id: 'confirm', title: 'Confirm the next step', detail: 'Follow the department’s published instructions. This sample does not submit an application.' },
] }] };
export const office: PreviewCard = { title: 'Sample government office', detail: 'Address and opening hours appear here when verified data is supplied.', map: true, actions: ['Directions', 'Copy address'] };
export const contact: PreviewCard = { title: 'Department contact', detail: 'Phone: not supplied\nEmail: not supplied', actions: ['Call', 'Email', 'Copy'] };
export const website: PreviewCard = { title: 'Official service website', detail: 'The validated department domain will appear here.', actions: ['Open official website'] };
export const document: PreviewCard = { title: 'Service application form', detail: 'Document code · PDF · Language — unavailable in this fixture', actions: ['View', 'Download'] };
