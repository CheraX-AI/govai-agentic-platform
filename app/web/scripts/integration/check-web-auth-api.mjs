import assert from 'node:assert/strict'
import {
  browserAuthAdapter,
  WebAuthError,
} from '../../src/services/browserAuthAdapter.ts'

const originalFetch = globalThis.fetch
const originalStorageDescriptor =
  Object.getOwnPropertyDescriptor(globalThis, 'sessionStorage')
const storage = new Map()
const calls = []
const csrf = 'A'.repeat(43)
const tabKey = 'govai-web-tab-session'
const now = Date.now()

let loggedIn = false
let denied = false

globalThis.sessionStorage = {
  getItem: key => storage.get(key) ?? null,
  setItem: (key, value) => storage.set(key, String(value)),
  removeItem: key => storage.delete(key),
}

try {
  globalThis.fetch = async (url, options) => {
    const endpoint = new URL(url).pathname.split('/').pop()
    calls.push({ endpoint, options })

    assert.equal(options.credentials, 'include')
    assert.equal(options.headers['X-GovAI-Web'], '1')
    assert.equal(options.cache, 'no-store')
    assert.equal(options.redirect, 'error')

    if (denied) {
      return Response.json(
        { code: 'session_rejected', error: 'private detail' },
        { status: 401 },
      )
    }

    if (endpoint === 'login') {
      loggedIn = true
      return Response.json({ csrf_token: csrf })
    }

    if (!loggedIn) {
      return Response.json(
        { code: 'session_rejected' },
        { status: 401 },
      )
    }

    if (endpoint === 'csrf') {
      return Response.json({ csrf_token: csrf })
    }

    if (endpoint === 'session') {
      return Response.json({
        subject: 'synthetic-subject',
        expires_at: new Date(now + 8 * 60 * 60_000).toISOString(),
        idle_expires_at: new Date(now + 30 * 60_000).toISOString(),
      })
    }

    assert.ok(['refresh', 'logout'].includes(endpoint))
    assert.equal(options.method, 'POST')
    assert.equal(options.headers['X-CSRF-Token'], csrf)
    assert.equal(options.body, undefined)

    if (endpoint === 'logout') loggedIn = false
    return new Response(null, { status: 204 })
  }

  const session = await browserAuthAdapter.login(
    'test@example.test',
    'synthetic password',
  )

  assert.equal(session.kind, 'server')
  assert.equal(session.expiresAt, now + 8 * 60 * 60_000)
  assert.equal(session.idleExpiresAt, now + 30 * 60_000)

  const loginCall = calls.find(call => call.endpoint === 'login')
  assert.deepEqual(JSON.parse(loginCall.options.body), {
    identifier: 'test@example.test',
    password: 'synthetic password',
  })

  assert.equal(
    (await browserAuthAdapter.restore()).userId,
    'synthetic-subject',
  )

  await browserAuthAdapter.refresh()
  await browserAuthAdapter.logout()
  assert.equal(storage.has(tabKey), false)
  assert.equal('createMockSession' in browserAuthAdapter, false)

  denied = true
  storage.set(tabKey, csrf)
  assert.equal(await browserAuthAdapter.restore(), null)
  assert.equal(storage.has(tabKey), false)
  await browserAuthAdapter.logout()

  await assert.rejects(
    browserAuthAdapter.login('test@example.test', 'wrong'),
    error => error instanceof WebAuthError
      && !error.message.includes('private detail'),
  )

  storage.set(tabKey, csrf)
  globalThis.fetch = async () => {
    throw new Error('private network detail')
  }

  await assert.rejects(
    browserAuthAdapter.restore(),
    /service is unavailable/,
  )
} finally {
  globalThis.fetch = originalFetch

  if (originalStorageDescriptor) {
    Object.defineProperty(
      globalThis,
      'sessionStorage',
      originalStorageDescriptor,
    )
  } else {
    Reflect.deleteProperty(globalThis, 'sessionStorage')
  }
}

console.log('PASS: web login, session expiry, CSRF, logout, rejected sessions and safe errors')