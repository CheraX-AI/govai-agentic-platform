import assert from 'node:assert/strict'
import { notificationService as service } from '../../src/services/notificationService.ts'

const originalFetch = globalThis.fetch
const originalStorageDescriptor =
  Object.getOwnPropertyDescriptor(globalThis, 'sessionStorage')
const csrf = 'A'.repeat(43)
let owned = csrf

// Override the test property without invoking a real storage getter.

Object.defineProperty(globalThis, 'sessionStorage', {
  configurable: true,
  writable: true,
  value: { getItem: () => owned, removeItem: () => { owned = null } },
})
const id = '00000000-0000-4000-8000-000000000001'
const row = {
  id, event_type: 'citizen.password.changed', priority: 'high', locale: 'en',
  title: 'Password changed', message_body: 'Synthetic account notification.',
  created_at: '2026-12-02T00:00:00Z', read_at: null,
}
const channels = {
  email_enabled: true, in_app_enabled: true, locale: 'en', security_in_app_required: true,
}
const signal = new AbortController().signal
let calls = 0
let status = 200
let invalid = false
let read = false
try {
  globalThis.fetch = async (url, options) => {
    assert.equal(options.credentials, 'include')
    assert.equal(options.cache, 'no-store')
    assert.equal(options.redirect, 'error')
    assert.equal(options.headers['Authorization'], undefined)
    if (String(url).endsWith('/csrf')) return Response.json({ csrf_token: csrf })
    calls++
    assert.equal(new URL(url).pathname, '/api/v1/web/notifications')
    assert.equal(options.headers['X-CSRF-Token'], csrf)
    assert.equal(options.method, 'POST')
    if (status !== 200) return new Response('private upstream details', { status })
    const input = JSON.parse(options.body)
    if (invalid) return Response.json({ items: [{ ...row, event_type: 'untrusted' }] })
    switch (input.action) {
      case 'list':
        assert.equal(input.cursor, undefined)
        return Response.json({ items: [{ ...row, read_at: read ? row.created_at : null }],
          next_cursor: null })
      case 'unread': return Response.json({ unread_count: read ? 0 : 1 })
      case 'read':
        assert.equal(input.id, id)
        read = true
        return new Response(null, { status: 204 })
      case 'preferences': return Response.json(channels)
      case 'save_preferences':
        assert.deepEqual(input, {
          action: 'save_preferences', email_enabled: false, in_app_enabled: true,
        })
        return Response.json({ ...channels, email_enabled: false })
      default: assert.fail('unexpected operation')
    }
  }
  assert.equal((await service.list(null, signal)).items[0].id, id)
  assert.equal(await service.unreadCount(signal), 1)
  await service.markRead(id, signal)
  assert.equal(await service.unreadCount(signal), 0)
  assert.equal((await service.list(null, signal)).items[0].read_at, row.created_at)
  assert.equal((await service.getPreferences(signal)).email_enabled, true)
  assert.equal((await service.savePreferences({
    email_enabled: false, in_app_enabled: true,
  }, signal)).email_enabled, false)
  const before = calls
  owned = 'B'.repeat(43)
  await assert.rejects(service.markRead(id, signal), /session ended/)
  assert.equal(calls, before, 'a replaced session must not make a mutation')
  owned = csrf
  for (status of [401, 403, 429, 503]) {
    await assert.rejects(service.list(null, signal), error =>
      !error.message.includes('private upstream'))
  }
  status = 200
  invalid = true
  await assert.rejects(service.list(null, signal))
  invalid = false
  const aborted = new AbortController()
  aborted.abort()
  await assert.rejects(service.list(null, aborted.signal), { name: 'AbortError' })
  await assert.rejects(service.markRead('../other', signal))
} finally {
  globalThis.fetch = originalFetch

  // Restore the original value or getter and all of its property settings.

  if (originalStorageDescriptor) {
    Object.defineProperty(globalThis, 'sessionStorage', originalStorageDescriptor)
  } else {
    Reflect.deleteProperty(globalThis, 'sessionStorage')
  }
}
console.log('PASS notification session/CSRF transport, read state, preferences and safe errors')
