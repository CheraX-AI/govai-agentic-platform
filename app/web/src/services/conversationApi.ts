// Reads and deletes saved chats through the auth-service conversations route.
import { ownedWebCSRF, WebAuthError, withWebSession } from './browserAuthAdapter.ts'
import { isConversationId } from './chatApi.ts'

export type ConversationSummary = { id: string; title: string; createdAt: number; lastTurnAt: number }
export type ConversationPage = { conversations: ConversationSummary[]; nextOffset?: number }
export type SavedTurn = { seq: number; question: string; answer: string; createdAt: number; answeredAt?: number }
export type TurnPage = { turns: SavedTurn[]; nextBefore?: number }

// kind 'missing' means this server has no history route yet; 'session' means log in again.
export class HistoryError extends Error {
  kind: 'missing' | 'session' | 'unavailable'
  constructor(kind: HistoryError['kind'], message: string) { super(message); this.kind = kind }
}

const unavailable = () => new HistoryError('unavailable', 'Chat history is unavailable. Please try again later.')
const ended = () => new HistoryError('session', 'Your session ended. Please log in again.')
const record = (value: unknown): value is Record<string, unknown> =>
  typeof value === 'object' && value !== null && !Array.isArray(value)
const time = (value: unknown) => typeof value === 'string' && value.length <= 40 ? Date.parse(value) : NaN
const count = (value: unknown, max: number) => Number.isInteger(value) && (value as number) >= 0 && (value as number) <= max

async function request(payload: Record<string, unknown>, signal: AbortSignal): Promise<unknown> {
  const base = new URL(import.meta.env?.VITE_AUTH_API_URL ?? 'https://localhost:5001')
  if (base.protocol !== 'https:' || base.username || base.password || base.search ||
      base.hash || base.pathname !== '/') throw unavailable()
  const bounded = AbortSignal.any([signal, AbortSignal.timeout(15_000)])
  const response = await withWebSession(async () => {
    bounded.throwIfAborted()
    let csrf: string
    try { csrf = await ownedWebCSRF() }
    catch (error) { throw error instanceof WebAuthError && error.status === 401 ? ended() : unavailable() }
    bounded.throwIfAborted()
    try {
      return await fetch(new URL('/api/v1/web/conversations', base), {
        method: 'POST', credentials: 'include', cache: 'no-store', redirect: 'error', signal: bounded,
        headers: { 'X-GovAI-Web': '1', 'X-CSRF-Token': csrf, 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      })
    } catch {
      if (signal.aborted) signal.throwIfAborted()
      throw unavailable()
    }
  })
  if (response.status === 401) throw ended()
  if (response.status === 404 || response.status === 405) {
    throw new HistoryError('missing', 'Chat history is not available on this server yet.')
  }
  if (response.status === 429) throw new HistoryError('unavailable', 'Too many requests. Please wait and retry.')
  if (payload.action === 'delete') {
    if (response.status !== 204) throw unavailable()
    return undefined
  }
  if (response.status !== 200) throw unavailable()
  const text = await response.text()
  if (text.length > 512 * 1024) throw unavailable()
  try { return JSON.parse(text) as unknown } catch { throw unavailable() }
}

// A chat with no readable title is still listed, as "Untitled chat".
export function readConversationPage(value: unknown): ConversationPage {
  if (!record(value) || !Array.isArray(value.conversations) || value.conversations.length > 50) throw unavailable()
  const conversations = value.conversations.map(item => {
    if (!record(item) || !isConversationId(item.id)) throw unavailable()
    const createdAt = time(item.created_at), lastTurnAt = time(item.last_turn_at)
    if (!Number.isFinite(createdAt) || !Number.isFinite(lastTurnAt)) throw unavailable()
    const title = typeof item.title === 'string' && item.title.trim() ? item.title.trim().slice(0, 200) : 'Untitled chat'
    return { id: item.id, title, createdAt, lastTurnAt }
  })
  if (value.next_offset != null && !count(value.next_offset, 10_050)) throw unavailable()
  return { conversations, ...(value.next_offset != null ? { nextOffset: value.next_offset as number } : {}) }
}

export function readTurnPage(value: unknown): TurnPage {
  if (!record(value) || !Array.isArray(value.turns) || value.turns.length > 50) throw unavailable()
  const turns = value.turns.map(item => {
    if (!record(item) || !count(item.seq, 1_000_000) || typeof item.question !== 'string' ||
        typeof item.answer !== 'string' || item.answer.length > 32768) throw unavailable()
    const createdAt = time(item.created_at)
    const answeredAt = item.answered_at == null ? undefined : time(item.answered_at)
    if (!Number.isFinite(createdAt) || (answeredAt !== undefined && !Number.isFinite(answeredAt))) throw unavailable()
    return { seq: item.seq as number, question: item.question, answer: item.answer, createdAt, ...(answeredAt !== undefined ? { answeredAt } : {}) }
  })
  if (value.next_before != null && !count(value.next_before, 1_000_000)) throw unavailable()
  return { turns, ...(value.next_before != null ? { nextBefore: value.next_before as number } : {}) }
}

export async function listConversations(signal: AbortSignal, offset = 0, limit = 20) {
  return readConversationPage(await request({ action: 'list', offset, limit }, signal))
}

export async function loadTurns(id: string, signal: AbortSignal, before?: number, limit = 30) {
  if (!isConversationId(id)) throw unavailable()
  return readTurnPage(await request({ action: 'turns', conversation_id: id, ...(before !== undefined ? { before } : {}), limit }, signal))
}

export async function deleteConversation(id: string, signal: AbortSignal) {
  if (!isConversationId(id)) throw unavailable()
  await request({ action: 'delete', conversation_id: id }, signal)
}

// Groups chats newest first into Today, Yesterday, Previous 7 days, Previous 30 days and month names.
export function groupByDate(items: ConversationSummary[], now = Date.now()) {
  const day = new Date(now)
  day.setHours(0, 0, 0, 0)
  const today = day.getTime(), dayMs = 86_400_000
  const groups: { label: string; items: ConversationSummary[] }[] = []
  for (const item of items) {
    const label = item.lastTurnAt >= today ? 'Today'
      : item.lastTurnAt >= today - dayMs ? 'Yesterday'
        : item.lastTurnAt >= today - 7 * dayMs ? 'Previous 7 days'
          : item.lastTurnAt >= today - 30 * dayMs ? 'Previous 30 days'
            : new Date(item.lastTurnAt).toLocaleDateString('en', { month: 'long', year: 'numeric' })
    const last = groups[groups.length - 1]
    if (last?.label === label) last.items.push(item)
    else groups.push({ label, items: [item] })
  }
  return groups
}
