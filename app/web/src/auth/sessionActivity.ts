import type { BrowserSession } from './types'

export const ACTIVITY_REPORT_INTERVAL = 60_000
export const TOKEN_REFRESH_INTERVAL = 120_000

export function sessionDeadline(session: BrowserSession): number {
  return Math.min(session.expiresAt, session.idleExpiresAt ?? session.expiresAt)
}

// Only unreported user input can schedule an activity heartbeat.
export function activityDue(
  lastInput: number,
  acknowledged: number,
  lastAttempt: number,
  now: number,
  visible: boolean,
): boolean {
  return visible && lastInput > acknowledged && now - lastAttempt >= ACTIVITY_REPORT_INTERVAL
}
