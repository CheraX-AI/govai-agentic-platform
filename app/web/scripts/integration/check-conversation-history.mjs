// Chat history client: request shape, response checks, errors and date grouping.
// Run: node scripts/integration/check-conversation-history.mjs
import assert from 'node:assert/strict'
import {
  deleteConversation, groupByDate, HistoryError, listConversations, loadTurns,
} from '../../src/services/conversationApi.ts'
import { createConversationIdTracker } from '../../src/chat/conversationId.ts'

const id = '3f2b8c1e-9a4d-4f6b-8c2e-1d7a5b9e0f34'
const signal = new AbortController().signal
const original = globalThis.fetch
const originalStorage = globalThis.sessionStorage
globalThis.sessionStorage = { getItem: () => 'A'.repeat(43) }

// A fake gateway: answers CSRF, records each history body and replies with the given response
function gateway(reply) {
  const calls = []
  globalThis.fetch = async (url, options) => {
    if (String(url).endsWith('/csrf')) return Response.json({ csrf_token: 'A'.repeat(43) })
    calls.push({ url: String(url), body: JSON.parse(options.body), headers: options.headers })
    return typeof reply === 'function' ? reply() : reply
  }
  return calls
}

try {
  // List: POST with the list action; titles fall back to "Untitled chat"
  let calls = gateway(Response.json({
    conversations: [
      { id, title: '  How do I renew my passport?  ', created_at: '2026-12-01T10:00:00Z', last_turn_at: '2026-12-06T09:00:00Z' },
      { id: '01936f3e-7b2a-7c4d-9e5f-0a1b2c3d4e5f', title: null, created_at: '2026-11-01T10:00:00Z', last_turn_at: '2026-11-02T10:00:00Z' },
    ],
    next_offset: 20,
  }))
  const page = await listConversations(signal)
  assert.ok(calls[0].url.endsWith('/api/v1/web/conversations'))
  assert.deepEqual(calls[0].body, { action: 'list', offset: 0, limit: 20 })
  assert.equal(calls[0].headers['X-GovAI-Web'], '1')
  assert.equal(page.conversations[0].title, 'How do I renew my passport?')
  assert.equal(page.conversations[1].title, 'Untitled chat')
  assert.equal(page.nextOffset, 20)

  // A malformed ID or date is rejected, not shown
  gateway(Response.json({ conversations: [{ id: 'nope', title: 'x', created_at: '2026-12-01T10:00:00Z', last_turn_at: '2026-12-01T10:00:00Z' }] }))
  await assert.rejects(listConversations(signal), HistoryError)
  gateway(Response.json({ conversations: [{ id, title: 'x', created_at: 'yesterday', last_turn_at: '2026-12-01T10:00:00Z' }] }))
  await assert.rejects(listConversations(signal), HistoryError)

  // Turns: oldest first as sent, with the cursor for earlier messages
  calls = gateway(Response.json({
    turns: [{ seq: 4, question: 'Q', answer: 'A', created_at: '2026-12-06T09:00:00Z', answered_at: '2026-12-06T09:00:05Z' }],
    next_before: 4,
  }))
  const turns = await loadTurns(id, signal, 9)
  assert.deepEqual(calls[0].body, { action: 'turns', conversation_id: id, before: 9, limit: 30 })
  assert.equal(turns.turns[0].question, 'Q')
  assert.equal(turns.nextBefore, 4)
  await assert.rejects(loadTurns('../other', signal), HistoryError)

  // Delete expects 204
  calls = gateway(new Response(null, { status: 204 }))
  await deleteConversation(id, signal)
  assert.deepEqual(calls[0].body, { action: 'delete', conversation_id: id })

  // Errors: missing route, ended session, server failure
  gateway(() => new Response(null, { status: 404 }))
  await assert.rejects(listConversations(signal), error => error instanceof HistoryError && error.kind === 'missing')
  gateway(() => new Response(null, { status: 401 }))
  await assert.rejects(listConversations(signal), error => error instanceof HistoryError && error.kind === 'session')
  gateway(() => new Response(null, { status: 502 }))
  await assert.rejects(listConversations(signal), error => error instanceof HistoryError && error.kind === 'unavailable')

  // Grouping by last activity, newest first
  const now = new Date(2026, 11, 6, 15, 0).getTime()
  const at = (days, hours = 12) => new Date(2026, 11, 6 - days, hours).getTime()
  const item = (key, time) => ({ id: key, title: key, createdAt: time, lastTurnAt: time })
  const groups = groupByDate([item('a', at(0, 9)), item('b', at(1)), item('c', at(3)), item('d', at(20)), item('e', at(60))], now)
  assert.deepEqual(groups.map(group => group.label), ['Today', 'Yesterday', 'Previous 7 days', 'Previous 30 days', 'October 2026'])

  // A saved chat is continued with its own ID; a reply from before opening it is dropped
  const tracker = createConversationIdTracker()
  const before = tracker.snapshot()
  tracker.adopt(id)
  assert.equal(tracker.current(), id)
  assert.equal(tracker.ensure(), id)
  assert.equal(tracker.save(before, 'ignored'), false)
  assert.equal(tracker.current(), id)

  console.log('conversation history checks passed')
} finally {
  globalThis.fetch = original
  globalThis.sessionStorage = originalStorage
}
