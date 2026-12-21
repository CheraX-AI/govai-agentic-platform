// Picks the choices a finished GovAI reply offers above the message box.
import type { ThreadMessage } from '@assistant-ui/react'
import { BLOCKS_PART, partBlocks } from './assistant/convert'
import type { ClarificationBlock } from './types'

// The choices of a finished GovAI reply, or none.
export function latestChoices(message: ThreadMessage | undefined): ClarificationBlock | undefined {
  if (!message || message.role !== 'assistant' || message.metadata.isOptimistic || message.metadata.custom.progress) return undefined
  const data = message.content.find(part => part.type === 'data' && part.name === BLOCKS_PART)
  const blocks = data?.type === 'data' ? partBlocks(data.data) : []
  return blocks.find((block): block is ClarificationBlock => block.type === 'clarification')
}
