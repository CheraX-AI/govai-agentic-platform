import { useCallback, useEffect, useRef, useState } from 'react'
import type { ReactNode } from 'react'
import { browserAuthAdapter, SESSION_NOTICE } from '../services/browserAuthAdapter'
import { AuthContext } from './AuthContext'
import type { AuthenticationAdapter, AuthState } from './types'
import { activityDue, sessionDeadline, TOKEN_REFRESH_INTERVAL } from './sessionActivity'

const defaultAdapter = browserAuthAdapter

export function AuthProvider({ children, adapter = defaultAdapter }: { children: ReactNode; adapter?: AuthenticationAdapter }) {
  const [state, setState] = useState<AuthState>({ status: 'checking' })
  const current = useRef<AuthState>(state)
  const generation = useRef(0)
  const mounted = useRef(false)
  const publish = useCallback((next: AuthState) => { current.current = next; if (mounted.current) setState(next) }, [])
  const retry = useCallback(async (options?: { background?: boolean }) => {
    const previous = current.current
    const wasAuthenticated = previous.status === 'authenticated'
    const request = ++generation.current
    // A background check keeps a valid session's page on screen while the server confirms it.
    const quiet = options?.background === true && previous.status === 'authenticated' && sessionDeadline(previous.session) > Date.now()
    if (!quiet) publish({ status: 'checking' })
    try {
      const session = await adapter.restore()
      if (!mounted.current || request !== generation.current) return
      if (!session || sessionDeadline(session) <= Date.now()) {
        publish({ status: 'unauthenticated', reason: wasAuthenticated ? 'expired' : undefined })
        return
      }
      if (quiet && previous.status === 'authenticated' && session.userId !== previous.session.userId) {
        // Another account must never inherit the open page: clear it before showing the new session.
        publish({ status: 'checking' })
        await new Promise(resolve => setTimeout(resolve))
        if (!mounted.current || request !== generation.current) return
      }
      publish({ status: 'authenticated', session })
    } catch {
      // A failed background check keeps the page; the next activity check tries again.
      if (!quiet && mounted.current && request === generation.current) publish({ status: 'error' })
    }
  }, [adapter, publish])
  const logout = useCallback(async () => {
    const request = ++generation.current
    // Clear protected state immediately, even when storage cleanup fails.
    publish({ status: 'checking' })
    try {
      await adapter.logout()
      if (mounted.current && request === generation.current) publish({ status: 'unauthenticated' })
    } catch { if (mounted.current && request === generation.current) publish({ status: 'error' }) }
  }, [adapter, publish])
  const login = useCallback(async (identifier: string, password: string) => {
    const request = ++generation.current
    publish({ status: 'checking' })
    try {
      const session = await adapter.login(identifier, password)
      if (!mounted.current || request !== generation.current) return false
      publish({ status: 'authenticated', session })
      return true
    } catch (error) {
      if (mounted.current && request === generation.current) publish({ status: 'unauthenticated' })
      throw error
    }
  }, [adapter, publish])
  useEffect(() => {
    mounted.current = true
    void retry()
    function checkExpiry() {
      const snapshot = current.current
      if (snapshot.status === 'authenticated' && sessionDeadline(snapshot.session) <= Date.now()) {
        // Another tab may have extended idle time; ask the server before ending the session.
        void retry()
      }
    }
    const interval = setInterval(checkExpiry, 250)
    const sessionChanged = (event: StorageEvent) => {
      if (event.key === SESSION_NOTICE && adapter === defaultAdapter) void retry()
    }
    addEventListener('storage', sessionChanged)
    addEventListener('focus', checkExpiry)
    addEventListener('popstate', checkExpiry)
    addEventListener('pageshow', checkExpiry)
    document.addEventListener('visibilitychange', checkExpiry)
    const cancel = () => { mounted.current = false; generation.current += 1 }
    return () => {
      cancel(); clearInterval(interval)
      removeEventListener('storage', sessionChanged)
      removeEventListener('focus', checkExpiry); removeEventListener('popstate', checkExpiry); removeEventListener('pageshow', checkExpiry); document.removeEventListener('visibilitychange', checkExpiry)
    }
  }, [adapter, retry, publish])
  useEffect(() => {
    if (state.status !== 'authenticated') return
    let lastInput = 0
    let acknowledged = 0
    let lastAttempt = Number.NEGATIVE_INFINITY
    let lastRefresh = Date.now()
    let inFlight = false
    let cancelled = false

    const tick = () => {
      const snapshot = current.current
      if (cancelled || inFlight || snapshot.status !== 'authenticated') return
      const now = Date.now()
      if (sessionDeadline(snapshot.session) <= now) { void retry(); return }
      const visible = document.visibilityState === 'visible'
      const userActive = activityDue(lastInput, acknowledged, lastAttempt, now, visible)
      if (!visible || (!userActive && now - lastRefresh < TOKEN_REFRESH_INTERVAL)) return

      const reported = lastInput
      const request = generation.current
      if (userActive) lastAttempt = now
      inFlight = true
      void (async () => {
        try {
          const session = userActive
            ? await adapter.activity()
            : (await adapter.refresh(), await adapter.restore())
          if (cancelled || !mounted.current || request !== generation.current) return
          if (!session || sessionDeadline(session) <= Date.now()) { void retry(); return }
          if (session.userId !== snapshot.session.userId) throw new Error('Session identity changed.')
          lastRefresh = Date.now()
          if (userActive) acknowledged = reported
          publish({ status: 'authenticated', session })
        } catch {
          if (!cancelled && mounted.current && request === generation.current) void retry()
        } finally { inFlight = false }
      })()
    }

    const interact = (event: Event) => {
      if (!event.isTrusted || document.visibilityState !== 'visible') return
      lastInput = Date.now()
      tick()
    }
    const events = ['pointerdown', 'keydown', 'wheel', 'touchstart'] as const
    for (const event of events) document.addEventListener(event, interact, { passive: true })
    const interval = setInterval(tick, 1_000)
    const check = () => { void retry({ background: true }) }
    addEventListener('focus', check)
    return () => {
      cancelled = true
      clearInterval(interval)
      for (const event of events) document.removeEventListener(event, interact)
      removeEventListener('focus', check)
    }
  }, [state.status, adapter, retry, publish])
  return <AuthContext.Provider value={{ state, retry, login, logout }}>{children}</AuthContext.Provider>
}
