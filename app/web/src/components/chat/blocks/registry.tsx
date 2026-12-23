// Maps each block type to its component; unknown types render nothing.
import type { ComponentType } from 'react'
import type { Block, BlockType } from '../../../chat/types'
import { ApplicationDraftBlock } from './ApplicationDraftBlock'
import { ClarificationBlock } from './ClarificationBlock'
import { DocumentChecklistBlock } from './DocumentChecklistBlock'
import { DownloadBlock } from './DownloadBlock'
import { FeesBlock } from './FeesBlock'
import { FollowUpQuestionsBlock } from './FollowUpQuestionsBlock'
import { NoticeBlock } from './NoticeBlock'
import { OfficeDetailsBlock } from './OfficeDetailsBlock'
import { StepsBlock } from './StepsBlock'
import { TextBlock } from './TextBlock'

// onAsk sends a chosen option as the citizen's next message; busy disables it while a reply loads.
export type BlockActions = { onAsk?: (text: string) => void; busy?: boolean }

type Registry = { [K in BlockType]: ComponentType<{ block: Extract<Block, { type: K }> } & BlockActions> }

const registry: Registry = {
  text: TextBlock,
  steps: StepsBlock,
  document_checklist: DocumentChecklistBlock,
  office_details: OfficeDetailsBlock,
  download: DownloadBlock,
  fees: FeesBlock,
  clarification: ClarificationBlock,
  notice: NoticeBlock,
  follow_up_questions: FollowUpQuestionsBlock,
  application_draft: ApplicationDraftBlock,
}

export function BlockView({ block, ...actions }: { block: Block } & BlockActions) {
  const View = Object.hasOwn(registry, block.type) ? registry[block.type] as ComponentType<{ block: Block } & BlockActions> : undefined
  return View ? <View block={block} {...actions} /> : null
}
