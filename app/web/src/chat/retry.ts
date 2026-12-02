// Automatic retries of one question: a lost reply is asked again once, an answer still being made is collected with backoff.

// A timeout or lost connection is asked again once, after 1-2s, so many apps do not retry at the same moment
export const TIMEOUT_RETRIES = 1
export const TIMEOUT_RETRY_DELAY_MS = 1000

// An answer still being made is asked for again after Retry-After or a doubling delay, for at most 45s (the agent's in-flight limit)
export const PENDING_FIRST_DELAY_MS = 1000
export const PENDING_MAX_DELAY_MS = 8000
export const PENDING_TOTAL_MS = 45_000
export const RETRY_AFTER_MAX_MS = 10_000

export type RetryState = { timeouts: number; pendingWaits: number; waitedMs: number }
export type RetryPlan = { delayMs: number; state: RetryState }

export function startRetries(): RetryState {
  return { timeouts: 0, pendingWaits: 0, waitedMs: 0 }
}

// The wait before asking again and the next state, or null when the error is shown to the citizen
export function planRetry(error: unknown, state: RetryState, random: () => number = Math.random): RetryPlan | null {
  const failure = error as { status?: unknown; code?: unknown; retryAfterMs?: unknown } | null
  if (failure?.code === 'answer_pending') {
    const backoff = Math.min(PENDING_FIRST_DELAY_MS * 2 ** state.pendingWaits, PENDING_MAX_DELAY_MS)
    const asked = typeof failure.retryAfterMs === 'number' ? Math.min(failure.retryAfterMs, RETRY_AFTER_MAX_MS) : 0
    const delayMs = Math.min(Math.max(asked, backoff), PENDING_TOTAL_MS - state.waitedMs)
    if (delayMs <= 0) return null
    return { delayMs, state: { ...state, pendingWaits: state.pendingWaits + 1, waitedMs: state.waitedMs + delayMs } }
  }
  if ((failure?.status === 504 || failure?.code === 'unconfirmed') && state.timeouts < TIMEOUT_RETRIES) {
    const delayMs = TIMEOUT_RETRY_DELAY_MS + Math.floor(random() * TIMEOUT_RETRY_DELAY_MS)
    return { delayMs, state: { ...state, timeouts: state.timeouts + 1 } }
  }
  return null
}

// Resolves after ms, or at once when the request is cancelled
export function waitFor(ms: number, signal: AbortSignal): Promise<void> {
  return new Promise(resolve => {
    if (signal.aborted) { resolve(); return }
    const done = () => { clearTimeout(timer); signal.removeEventListener('abort', done); resolve() }
    const timer = setTimeout(done, ms)
    signal.addEventListener('abort', done, { once: true })
  })
}

// Sends until answered or the policy gives up; undefined when the request was cancelled or replaced (New Chat, reset)
export async function askWithRetries<T>(
  send: () => Promise<T>,
  signal: AbortSignal,
  isCurrent: () => boolean,
  wait: (ms: number, signal: AbortSignal) => Promise<void> = waitFor,
  random: () => number = Math.random,
): Promise<T | undefined> {
  let state = startRetries()
  for (;;) {
    try {
      return await send()
    } catch (error) {
      if (signal.aborted || !isCurrent()) return undefined
      const plan = planRetry(error, state, random)
      if (!plan) throw error
      state = plan.state
      await wait(plan.delayMs, signal)
      if (signal.aborted || !isCurrent()) return undefined
    }
  }
}
