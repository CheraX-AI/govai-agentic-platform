import type { MessagePresentation } from '../../../services/messageTemplates';

export type PreviewCard = { title: string; detail: string; actions?: string[]; map?: boolean };
export type TemplateExample = { id: string; title: string; question: string; answer: string; presentation?: MessagePresentation; cards?: PreviewCard[]; followUps?: string[] };
