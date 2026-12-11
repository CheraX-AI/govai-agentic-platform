// An information, important or warning note; only warnings use the warning colour.
import { strings } from '../../../chat/strings'
import type { NoticeBlock as Notice } from '../../../chat/types'

export function NoticeBlock({ block }: { block: Notice }) {
  return (
    <aside className={`block block-notice ${block.level}`} role="note" aria-label={block.title ?? strings.notice[block.level]}>
      <strong>{block.title ?? strings.notice[block.level]}</strong>
      <p>{block.text}</p>
    </aside>
  )
}
