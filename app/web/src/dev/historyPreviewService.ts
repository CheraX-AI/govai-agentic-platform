// Synthetic saved chats for the development preview: a fake list and fake turns, no backend.
import type { ConversationListService } from '../chat/useConversationList'
import { readReplyBlocks } from '../../../shared/chat/blocks.ts'
import type { ConversationSummary, TurnPage } from '../services/conversationApi'
import { blockFixtures } from './chatPreviewService'

const day = 86_400_000
const ids = ['0f6d1a2b-3c4d-4e5f-8a6b-7c8d9e0f1a2b', '1a2b3c4d-5e6f-4a7b-8c9d-0e1f2a3b4c5d', '2b3c4d5e-6f7a-4b8c-9d0e-1f2a3b4c5d6e', '3c4d5e6f-7a8b-4c9d-8e1f-2a3b4c5d6e7f']
const topics: [string, string, number][] = [
  ['Documents for a synthetic certificate', 'document-checklist', 0],
  ['Synthetic office opening hours', 'office-details', 1],
  ['ජාතික හැඳුනුම්පත (synthetic)', 'sinhala', 3],
  ['கடவுச்சீட்டு (synthetic)', 'tamil', 20],
]

export function createHistoryPreviewService(): ConversationListService & { loadTurns: (id: string, signal: AbortSignal, before?: number) => Promise<TurnPage> } {
  const now = Date.now()
  let saved: ConversationSummary[] = topics.map(([title, , age], index) => ({ id: ids[index], title, createdAt: now - age * day, lastTurnAt: now - age * day }))
  const wait = (signal: AbortSignal) => new Promise<void>((resolve, reject) => {
    const timer = setTimeout(resolve, 300)
    signal.addEventListener('abort', () => { clearTimeout(timer); reject(new DOMException('Preview cancelled', 'AbortError')) }, { once: true })
  })
  return {
    async list(signal, offset) {
      await wait(signal)
      const page = saved.slice(offset, offset + 3)
      return { conversations: page, ...(offset + 3 < saved.length ? { nextOffset: offset + 3 } : {}) }
    },
    async remove(id, signal) {
      await wait(signal)
      saved = saved.filter(item => item.id !== id)
    },
    async loadTurns(id, signal) {
      await wait(signal)
      const index = ids.indexOf(id)
      const [title, fixture, age] = topics[Math.max(0, index)]
      const reply = blockFixtures[fixture]
      const blocks = readReplyBlocks(reply)
      const at = new Date(now - age * day).toISOString()
      return { turns: [{ seq: 1, question: title, answer: reply.answer, createdAt: Date.parse(at), answeredAt: Date.parse(at), ...(blocks.length ? { blocks } : {}) }] }
    },
  }
}
