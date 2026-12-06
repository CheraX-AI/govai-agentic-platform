// Converts chat messages into Assistant UI thread messages: a text part plus a data part for blocks.
import type { ThreadMessageLike } from '@assistant-ui/react'
import { readBlocks } from '../../../../shared/chat/blocks.ts'
import type { Block, Message } from '../types'

// progress marks the synthetic reply that shows streamed text before the answer is complete.
export type ThreadEntry = Message & { progress?: 'running' | 'cancelled' | 'error' }

export const BLOCKS_PART = 'blocks'

const statuses = {
  running: { type: 'running' },
  cancelled: { type: 'incomplete', reason: 'cancelled' },
  error: { type: 'incomplete', reason: 'error' },
} as const

export function convertMessage(entry: ThreadEntry): ThreadMessageLike {
  const common = { id: entry.id, createdAt: new Date(entry.createdAt) }
  if (entry.sender === 'citizen') return { ...common, role: 'user', content: [{ type: 'text', text: entry.text }] }
  // Blocks are validated again here, so an injected service cannot bypass the contract.
  const blocks = readBlocks(entry.blocks)
  return {
    ...common,
    role: 'assistant',
    content: [
      { type: 'text', text: entry.text },
      ...(blocks.length ? [{ type: `data-${BLOCKS_PART}` as const, data: blocks }] : []),
    ],
    status: entry.progress ? statuses[entry.progress] : { type: 'complete', reason: 'stop' },
    metadata: { custom: entry.progress ? { progress: entry.progress } : {} },
  }
}

// The blocks carried by a converted message's data part, if any.
export function partBlocks(data: unknown): Block[] {
  return readBlocks(data)
}
