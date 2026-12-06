// Tests message conversion and the in-progress reply entry.
import { describe, expect, it } from 'vitest'
import { convertMessage, partBlocks } from './convert'
import { withProgress } from './runtime'

const citizen = { id: 'q1', sender: 'citizen' as const, text: 'Question', createdAt: 1000 }

describe('convertMessage', () => {
  it('converts a citizen message to a user text message', () => {
    expect(convertMessage(citizen)).toEqual({ id: 'q1', createdAt: new Date(1000), role: 'user', content: [{ type: 'text', text: 'Question' }] })
  })

  it('adds valid blocks as a data part and keeps the answer text', () => {
    const converted = convertMessage({
      id: 'a1', sender: 'ai', text: 'Answer', createdAt: 2000,
      blocks: [{ type: 'text', text: 'Block' }, { type: 'bogus' } as never],
    })
    expect(converted.role).toBe('assistant')
    expect(converted.content).toEqual([{ type: 'text', text: 'Answer' }, { type: 'data-blocks', data: [{ type: 'text', text: 'Block' }] }])
    expect(converted.status).toEqual({ type: 'complete', reason: 'stop' })
  })

  it('omits the data part when no block is valid', () => {
    const converted = convertMessage({ id: 'a1', sender: 'ai', text: 'Answer', createdAt: 0, blocks: [{ type: 'text', text: ' ' }] })
    expect(converted.content).toEqual([{ type: 'text', text: 'Answer' }])
  })

  it('marks progress entries as running or incomplete', () => {
    const base = { id: 'p', sender: 'ai' as const, text: 'Part', createdAt: 0 }
    expect(convertMessage({ ...base, progress: 'running' }).status).toEqual({ type: 'running' })
    expect(convertMessage({ ...base, progress: 'cancelled' }).status).toEqual({ type: 'incomplete', reason: 'cancelled' })
    expect(convertMessage({ ...base, progress: 'error' }).metadata?.custom).toEqual({ progress: 'error' })
  })

  it('reads blocks back from a data part', () => {
    expect(partBlocks([{ type: 'text', text: 'x' }])).toEqual([{ type: 'text', text: 'x' }])
    expect(partBlocks('x')).toEqual([])
  })
})

describe('withProgress', () => {
  it('adds a running reply while pending and keeps stopped partial text', () => {
    expect(withProgress([citizen], '', 'idle')).toEqual([citizen])
    const pending = withProgress([citizen], '', 'pending')
    expect(pending.at(-1)).toMatchObject({ id: 'progress-q1', sender: 'ai', text: '', progress: 'running' })
    expect(withProgress([citizen], 'Part', 'cancelled').at(-1)).toMatchObject({ text: 'Part', progress: 'cancelled' })
    expect(withProgress([citizen], 'Part', 'error').at(-1)).toMatchObject({ progress: 'error' })
  })
})
