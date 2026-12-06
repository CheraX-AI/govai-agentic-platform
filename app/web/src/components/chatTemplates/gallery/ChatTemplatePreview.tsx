import { chatTemplates } from '../registry'

export function ChatTemplatePreview({ index }: { index: number }) {
  const Template = (chatTemplates[index] ?? chatTemplates[0]).component
  return <Template />
}
