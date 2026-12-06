// A paragraph block, rendered through the same safe Markdown subset as plain answers.
import type { TextBlock as Text } from '../../../chat/types'
import { SafeMarkdown } from '../SafeMarkdown'

export function TextBlock({ block }: { block: Text }) {
  return <div className="block block-text"><SafeMarkdown text={block.text} /></div>
}
