// Tests which replies offer choices above the message box.
import type { ThreadMessage } from '@assistant-ui/react'
import { describe, expect, it } from 'vitest'
import { BLOCKS_PART } from './assistant/convert'
import { latestChoices } from './choices'

const choice = { type: 'clarification', question: 'Choose an option', options: [{ label: 'Confirm application' }, { label: 'Edit a detail' }] }

function message(role: string, blocks: unknown[], custom: Record<string, unknown> = {}, optimistic = false) {
  return {
    id: 'm1', role, createdAt: new Date(),
    content: [{ type: 'text', text: 'Synthetic reply' }, { type: 'data', name: BLOCKS_PART, data: blocks }],
    metadata: { isOptimistic: optimistic, custom },
  } as unknown as ThreadMessage
}

describe('latestChoices', () => {
  it('offers the choices of a finished GovAI reply', () => {
    expect(latestChoices(message('assistant', [{ type: 'text', text: 'x' }, choice]))?.options.map(o => o.label))
      .toEqual(['Confirm application', 'Edit a detail'])
  })

  it('offers nothing for the citizen, a reply still loading, or a reply without choices', () => {
    expect(latestChoices(message('user', [choice]))).toBeUndefined()
    expect(latestChoices(message('assistant', [choice], { progress: 'running' }))).toBeUndefined()
    expect(latestChoices(message('assistant', [choice], {}, true))).toBeUndefined()
    expect(latestChoices(message('assistant', [{ type: 'text', text: 'x' }]))).toBeUndefined()
    expect(latestChoices(undefined)).toBeUndefined()
  })
})
