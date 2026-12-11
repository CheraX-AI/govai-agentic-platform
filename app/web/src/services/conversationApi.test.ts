// Tests reading the saved-chat list: titles are trimmed and cut by code points.
import { describe, expect, it } from 'vitest'
import { readConversationPage } from './conversationApi'

const item = (title: unknown) => ({
  id: '0f8fad5b-d9cb-469f-a165-70867728950e', title,
  created_at: '2026-12-01T10:00:00Z', last_turn_at: '2026-12-01T10:05:00Z',
})

describe('readConversationPage', () => {
  it('cuts long titles at 200 code points without splitting a character', () => {
    const [summary] = readConversationPage({ conversations: [item('😀'.repeat(250))] }).conversations
    expect([...summary.title]).toHaveLength(200)
    expect(summary.title).toBe('😀'.repeat(200))
  })

  it('lists a chat without a readable title as untitled', () => {
    expect(readConversationPage({ conversations: [item('  ')] }).conversations[0].title).toBe('Untitled chat')
  })
})
