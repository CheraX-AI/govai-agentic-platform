// Shown while the sign-in session is confirmed, or when it cannot be confirmed.
import { useEffect, useRef } from 'react'
import { useAuth } from '../auth/AuthContext'
import '../styles/authStatus.css'

export function AuthStatusPage({ error = false }: { error?: boolean }) {
  const { retry } = useAuth()
  const heading = useRef<HTMLHeadingElement>(null)
  useEffect(() => { if (error) heading.current?.focus() }, [error])

  if (!error) return <main className="auth-status" aria-busy="true">
    <div className="auth-status-loader">
      <img src="/assets/figma/login/govai-emblem.png" width="57" height="48" alt="" />
      <span className="auth-status-spinner" aria-hidden="true" />
    </div>
    <p className="sr-only" role="status">Loading GovAI…</p>
  </main>

  return <main className="auth-status">
    <div className="auth-status-card">
      <img src="/assets/figma/login/govai-emblem.png" width="57" height="48" alt="" />
      <h1 ref={heading} tabIndex={-1}>We couldn’t confirm your sign-in</h1>
      <p role="alert">Please check your connection and try again.</p>
      <button className="primary-button" type="button" onClick={() => void retry()}>Try again</button>
      <a className="auth-status-link" href="/login">Go to login</a>
    </div>
  </main>
}
