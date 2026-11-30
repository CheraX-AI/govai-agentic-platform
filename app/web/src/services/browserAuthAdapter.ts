import type { AuthenticationAdapter, BrowserSession } from '../auth/types'

const TAB_SESSION = 'govai-web-tab-session'
export const SESSION_NOTICE = 'govai-web-session-changed'
const validCSRF = (value: unknown): value is string => typeof value === 'string' && /^[A-Za-z0-9_-]{43}$/.test(value)

let navigationChecked = false
function checkTabNavigation() {
  if (navigationChecked) return
  // A reload keeps this tab's login. A fresh document navigation starts at login.
  if (typeof window !== 'undefined') {
    const navigation = performance.getEntriesByType('navigation')[0] as PerformanceNavigationTiming | undefined
    if (navigation?.type !== 'reload') sessionStorage.removeItem(TAB_SESSION)
  }
  navigationChecked = true
}

function forgetTab() { sessionStorage.removeItem(TAB_SESSION) }
function announceSession() {
  // Only a change notice is shared; credentials never go into localStorage.
  try { localStorage.setItem(SESSION_NOTICE, crypto.randomUUID()) } catch { /* Focus checks remain available. */ }
}

export function withWebSession<T>(action: () => Promise<T>): Promise<T> { return exclusive(action) }

// CSRF is not a login credential. Matching it prevents an old tab adopting a new cookie.
export async function ownedWebCSRF(): Promise<string> {
  checkTabNavigation()
  const owned = sessionStorage.getItem(TAB_SESSION)
  if (!validCSRF(owned)) throw new WebAuthError(401, 'tab_session_ended')
  const current = await csrfToken()
  if (owned !== current) {
    forgetTab()
    throw new WebAuthError(401, 'tab_session_ended')
  }
  return owned
}

export class WebAuthError extends Error {
  status: number
  code: string
  constructor(status: number, code: string) {
    super(status === 401 ? 'Invalid email/NIC or password, or the account is not ready for login.' : status === 429 ? 'Too many attempts. Please wait before trying again.' : status === 409 ? 'An existing session must be logged out before signing in again.' : 'Unable to complete authentication. Please try again later.')
    this.status = status
    this.code = code
  }
}
async function request(path: string, method = 'GET', body?: unknown, csrf?: string) {
  const base = new URL(import.meta.env?.VITE_AUTH_API_URL ?? 'https://localhost:5001')
  if (base.protocol !== 'https:' || base.username || base.password || base.search || base.hash || base.pathname !== '/') throw new Error('Authentication configuration unavailable.')
  let response: Response
  try {
    response = await fetch(new URL('/api/v1/web/' + path, base), {
      method, credentials: 'include', cache: 'no-store', redirect: 'error', signal: AbortSignal.timeout(15_000),
      headers: { 'X-GovAI-Web': '1', ...(body ? { 'Content-Type': 'application/json' } : {}), ...(csrf ? { 'X-CSRF-Token': csrf } : {}) },
      ...(body ? { body: JSON.stringify(body) } : {}),
    })
  } catch { throw new Error('Authentication service is unavailable. Please try again later.') }
  if (!response.ok) {
    const result = await response.json().catch(() => null)
    throw new WebAuthError(response.status, typeof result?.code === 'string' ? result.code : 'request_failed')
  }
  return response.status === 204 ? undefined : response.json()
}
let queue: Promise<unknown> = Promise.resolve()
function exclusive<T>(action: () => Promise<T>): Promise<T> {
  const execute = () => {
    if (typeof window !== 'undefined' && !navigator.locks) throw new Error('This browser does not support secure session coordination.')
    return typeof navigator !== 'undefined' && navigator.locks ? navigator.locks.request('govai-web-session', action) : action()
  }
  const result = queue.then(execute, execute)
  queue = result.catch(() => undefined)
  return result
}
async function identity(): Promise<BrowserSession> {
  const value = await request('session')
  if (typeof value?.subject !== 'string' || !value.subject) throw new Error('Invalid session response.')
  const expiresAt = Date.parse(value.expires_at)
  const idleExpiresAt = Date.parse(value.idle_expires_at)
  if (!Number.isFinite(expiresAt) || !Number.isFinite(idleExpiresAt) || idleExpiresAt > expiresAt) throw new Error('Invalid session expiry response.')
  return { kind: 'server', userId: value.subject, createdAt: Date.now(), expiresAt, idleExpiresAt }
}
async function csrfToken(): Promise<string> {
  const value = await request('csrf')
  if (!validCSRF(value?.csrf_token)) throw new Error('Invalid session response.')
  return value.csrf_token
}
export const browserAuthAdapter: AuthenticationAdapter = {
  restore: () => exclusive(async () => {
    checkTabNavigation()
    if (!validCSRF(sessionStorage.getItem(TAB_SESSION))) return null
    let csrf: string
    try {
      csrf = await ownedWebCSRF()
    } catch (error) {
      if (!(error instanceof WebAuthError) || error.status !== 401) throw error
      forgetTab()
      return null
    }
    try { return await identity() } catch (error) {
      if (!(error instanceof WebAuthError) || error.status !== 401) throw error
      try {
        await request('refresh', 'POST', undefined, csrf)
        return await identity()
      } catch (error) {
        if (!(error instanceof WebAuthError) || error.status !== 401) throw error
        // Only this tab's session may be cleaned up; a replacement cookie is left alone.
        try { await request('logout', 'POST', undefined, csrf) }
        catch (cleanup) {
          if (!(cleanup instanceof WebAuthError) || (cleanup.status !== 401 && cleanup.code !== 'provider_revocation_pending')) throw cleanup
        }
        forgetTab()
        announceSession()
        return null
      }
    }
  }),
  login: (identifier, password) => exclusive(async () => {
    checkTabNavigation()
    // Verify tab storage before starting a server session.
    sessionStorage.setItem(TAB_SESSION, '')
    try {
      const previous = await csrfToken()
      await request('logout', 'POST', undefined, previous)
    } catch (error) {
      if (!(error instanceof WebAuthError) || (error.status !== 401 && error.code !== 'provider_revocation_pending')) throw error
    }
    forgetTab()
    announceSession()
    const result = await request('login', 'POST', { identifier, password })
    if (!validCSRF(result?.csrf_token)) throw new Error('Invalid session response.')
    sessionStorage.setItem(TAB_SESSION, result.csrf_token)
    announceSession()
    return identity()
  }),
  refresh: () => exclusive(async () => { await request('refresh', 'POST', undefined, await ownedWebCSRF()) }),
  activity: () => exclusive(async () => {
    await request('activity', 'POST', undefined, await ownedWebCSRF())
    return identity()
  }),
  logout: () => exclusive(async () => {
    try { await request('logout', 'POST', undefined, await ownedWebCSRF()) }
    catch (error) { if (!(error instanceof WebAuthError) || (error.status !== 401 && error.code !== 'provider_revocation_pending')) throw error }
    forgetTab()
    announceSession()
  }),
}
