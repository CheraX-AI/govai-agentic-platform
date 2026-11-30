import assert from 'node:assert/strict'
import { activityDue, sessionDeadline } from '../src/auth/sessionActivity.ts'
import { browserAuthAdapter } from '../src/services/browserAuthAdapter.ts'

const minute = 60_000
const session = { expiresAt: 8 * 60 * minute, idleExpiresAt: 30 * minute }
assert.equal(sessionDeadline(session), 30 * minute)
assert.equal(sessionDeadline({ ...session, idleExpiresAt: 9 * 60 * minute }), 8 * 60 * minute)
assert.equal(activityDue(0, 0, -Infinity, 29 * minute, true), false)
assert.equal(activityDue(29 * minute, 0, -Infinity, 29 * minute, true), true)
assert.equal(activityDue(29 * minute, 29 * minute, 29 * minute, 31 * minute, true), false)
assert.equal(activityDue(29 * minute + 1, 29 * minute, 29 * minute, 29 * minute + 2, true), false)
assert.equal(activityDue(30 * minute, 29 * minute, 29 * minute, 30 * minute, true), true)
assert.equal(activityDue(30 * minute, 29 * minute, 29 * minute, 31 * minute, false), false)
console.log('PASS idle/absolute deadlines, background polling, input throttling and hidden tabs')

// Synthetic transport only: these tests never contact a backend or use real credentials.
const originalFetch = globalThis.fetch
const originalStorage = globalThis.sessionStorage
const tabs = [new Map(), new Map()]
let tab = 0
globalThis.sessionStorage = {
  getItem: key => tabs[tab].get(key) ?? null,
  setItem: (key, value) => tabs[tab].set(key, value),
  removeItem: key => tabs[tab].delete(key),
}
const model = { now: Date.now(), created: 0, lastActivity: 0, cookie: false, active: false, access: false, broken: false, invalidMetadata: false, calls: [] }
let csrf = 'A'.repeat(43)
let loginNumber = 0
const max = 8 * 60 * minute
const response = (status, body) => new Response(status === 204 ? null : JSON.stringify(body), { status })
const alive = () => model.cookie && model.active && model.now < model.created + max && model.now < model.lastActivity + 30 * minute

globalThis.fetch = async (url, options) => {
  assert.equal(url.protocol, 'https:')
  assert.equal(options.credentials, 'include')
  assert.equal(options.cache, 'no-store')
  assert.equal(options.redirect, 'error')
  assert.equal(options.headers['X-GovAI-Web'], '1')
  const path = url.pathname
  model.calls.push(path)
  if (model.broken) return response(503, { code: 'session_unavailable' })
  if (path.endsWith('/login')) {
    if (model.cookie) return response(409, { code: 'logout_required' })
    assert.deepEqual(Object.keys(JSON.parse(options.body)).sort(), ['identifier', 'password'])
    model.created = model.lastActivity = model.now
    csrf = String.fromCharCode(65 + loginNumber++).repeat(43)
    model.cookie = model.active = model.access = true
    return response(200, { csrf_token: csrf })
  }
  if (path.endsWith('/session')) {
    return alive() && model.access ? response(200, {
      subject: 'synthetic-subject',
      expires_at: model.invalidMetadata ? 'invalid' : new Date(model.created + max).toISOString(),
      idle_expires_at: new Date(Math.min(model.created + max, model.lastActivity + 30 * minute)).toISOString(),
    }) : response(401, { code: 'session_rejected' })
  }
  if (path.endsWith('/csrf')) {
    if (!model.cookie || !model.active || model.now >= model.created + max) {
      model.cookie = false // Mirrors the backend's expired-cookie deletion header.
      return response(401, { code: 'session_rejected' })
    }
    return response(200, { csrf_token: csrf })
  }
  assert.equal(options.method, 'POST')
  assert.equal(options.body, undefined)
  assert.equal(options.headers['X-CSRF-Token'], csrf)
  if (path.endsWith('/logout')) {
    model.cookie = model.active = false
    return response(204)
  }
  if (path.endsWith('/refresh') || path.endsWith('/activity')) {
    if (!alive()) return response(401, { code: 'session_rejected' })
    model.access = true
    if (path.endsWith('/activity')) model.lastActivity = model.now
    return response(204)
  }
  throw new Error('Unexpected synthetic endpoint')
}

try {
  const first = await browserAuthAdapter.login('synthetic@example.test', 'synthetic-test-password')
  assert.equal(first.expiresAt, model.created + max)
  assert.equal(first.idleExpiresAt, model.created + 30 * minute)

  // A fresh tab cannot inherit a browser-wide login cookie.
  tab = 1
  const beforeFreshTab = model.calls.length
  assert.equal(await browserAuthAdapter.restore(), null)
  assert.equal(model.calls.length, beforeFreshTab)
  assert.ok(model.cookie)
  await browserAuthAdapter.login('replacement@example.test', 'synthetic-test-password')
  const replacement = tabs[1].get('govai-web-tab-session')
  tab = 0
  const beforeStaleTab = model.calls.length
  assert.equal(await browserAuthAdapter.restore(), null)
  assert.deepEqual(model.calls.slice(beforeStaleTab), ['/api/v1/web/csrf'])
  await assert.rejects(browserAuthAdapter.refresh(), error => error.status === 401)
  await assert.rejects(browserAuthAdapter.activity(), error => error.status === 401)
  await browserAuthAdapter.logout()
  assert.ok(model.cookie, 'old-tab logout must not delete the replacement cookie')
  tab = 1
  assert.equal(tabs[1].get('govai-web-tab-session'), replacement)
  assert.ok(await browserAuthAdapter.restore(), 'same-tab reload retains its binding')

  model.now += 4 * minute
  const originalActivity = model.lastActivity
  await browserAuthAdapter.refresh()
  assert.equal(model.lastActivity, originalActivity)

  model.access = false
  assert.ok(await browserAuthAdapter.restore())
  assert.equal(model.lastActivity, originalActivity)

  model.now += 20 * minute
  const extended = await browserAuthAdapter.activity()
  assert.ok(extended.idleExpiresAt > first.idleExpiresAt)
  assert.equal(extended.expiresAt, first.expiresAt)

  model.invalidMetadata = true
  await assert.rejects(browserAuthAdapter.restore(), /expiry response/)
  model.invalidMetadata = false

  model.broken = true
  await assert.rejects(browserAuthAdapter.restore(), error => error.status === 503)
  assert.equal(model.cookie, true)
  model.broken = false

  model.now = model.lastActivity + 30 * minute
  const start = model.calls.length
  assert.equal(await browserAuthAdapter.restore(), null)
  assert.ok(model.calls.slice(start).some(path => path.endsWith('/logout')))
  assert.equal(model.cookie, false)
  assert.ok(await browserAuthAdapter.login('synthetic@example.test', 'synthetic-test-password'))

  model.now = model.created + max
  assert.equal(await browserAuthAdapter.restore(), null)
  assert.equal(model.cookie, false)
  console.log('PASS adapter metadata, background refresh, activity, expiry cleanup and re-login')
  console.log('PASS new tab requires login, replacement ends old login, stale tab cannot refresh/activity/logout the replacement')
} finally {
  globalThis.fetch = originalFetch
  if (originalStorage === undefined) delete globalThis.sessionStorage
  else globalThis.sessionStorage = originalStorage
}
