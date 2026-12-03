import { ownedWebCSRF, WebAuthError, withWebSession } from './browserAuthAdapter.ts'
import type {
  ChannelPreferences, CitizenNotification, NotificationPage, NotificationService,
} from '../notifications/types'

const uuid = /^[0-9a-f]{8}-[0-9a-f]{4}-[1-8][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/
const unavailable = () => new Error('Notifications are unavailable. Please try again later.')
const object = (value: unknown): value is Record<string, unknown> =>
  typeof value === 'object' && value !== null && !Array.isArray(value)
const date = (value: unknown): value is string =>
  typeof value === 'string' && value.length <= 40 && Number.isFinite(Date.parse(value))

// Cookies identify the session; CSRF binds it to this tab. Tokens never enter the browser.

async function request(
  payload: Record<string, unknown>, signal: AbortSignal,
): Promise<unknown> {
  const base = new URL(import.meta.env?.VITE_AUTH_API_URL ?? 'https://localhost:5001')
  if (base.protocol !== 'https:' || base.username || base.password || base.search ||
      base.hash || base.pathname !== '/') throw unavailable()
  const bounded = AbortSignal.any([signal, AbortSignal.timeout(15_000)])
  const response = await withWebSession(async () => {
    bounded.throwIfAborted()
    let csrf: string
    try { csrf = await ownedWebCSRF() }
    catch (error) {
      if (error instanceof WebAuthError && error.status === 401) {
        throw new Error('Your session ended. Please log in again.')
      }
      throw unavailable()
    }
    bounded.throwIfAborted()
    try {
      return await fetch(new URL('/api/v1/web/notifications', base), {
        method: 'POST', credentials: 'include', cache: 'no-store', redirect: 'error',
        signal: bounded,
        headers: {
          'X-GovAI-Web': '1', 'X-CSRF-Token': csrf, 'Content-Type': 'application/json',
        },
        body: JSON.stringify(payload),
      })
    } catch {
      if (signal.aborted) signal.throwIfAborted()
      throw unavailable()
    }
  })
  if (!response.ok) {
    if (response.status === 401) throw new Error('Your session ended. Please log in again.')
    if (response.status === 429) throw new Error('Too many requests. Please wait and retry.')
    throw unavailable()
  }
  if (payload.action === 'read') {
    if (response.status !== 204) throw unavailable()
    return undefined
  }
  if (response.status !== 200) throw unavailable()
  const text = await response.text()
  if (text.length > 256 * 1024) throw unavailable()
  try { return JSON.parse(text) as unknown } catch { throw unavailable() }
}

function preferences(value: unknown): ChannelPreferences {
  if (!object(value) || typeof value.email_enabled !== 'boolean' ||
      typeof value.in_app_enabled !== 'boolean' || value.locale !== 'en' ||
      value.security_in_app_required !== true) throw unavailable()
  return {
    email_enabled: value.email_enabled, in_app_enabled: value.in_app_enabled,
    locale: 'en', security_in_app_required: true,
  }
}

function item(value: unknown): CitizenNotification {
  if (!object(value)) throw unavailable()
  const high = value.event_type === 'citizen.login.succeeded' ||
    value.event_type === 'citizen.password.changed'
  const normal = value.event_type === 'citizen.email.verified'
  if (typeof value.id !== 'string' || !uuid.test(value.id) || (!high && !normal) ||
      value.priority !== (high ? 'high' : 'normal') || value.locale !== 'en' ||
      typeof value.title !== 'string' || !value.title.trim() || value.title.length > 256 ||
      typeof value.message_body !== 'string' || !value.message_body.trim() ||
      value.message_body.length > 8192 || !date(value.created_at) ||
      (value.read_at !== null && (!date(value.read_at) ||
        Date.parse(value.read_at) < Date.parse(value.created_at)))) throw unavailable()
  return {
    id: value.id, event_type: value.event_type as CitizenNotification['event_type'],
    priority: high ? 'high' : 'normal', locale: 'en', title: value.title,
    message_body: value.message_body, created_at: value.created_at,
    read_at: value.read_at as string | null,
  }
}

// No automatic mutation retries: a lost response is checked by refreshing stored state.

export const notificationService: NotificationService = {
  async list(cursor, signal): Promise<NotificationPage> {
    if (cursor !== null && (!cursor || cursor.length > 256)) throw unavailable()
    const value = await request({ action: 'list', ...(cursor ? { cursor } : {}) }, signal)
    if (!object(value) || !Array.isArray(value.items) || value.items.length > 20 ||
        (value.next_cursor !== null && (typeof value.next_cursor !== 'string' ||
          !value.next_cursor || value.next_cursor.length > 256))) throw unavailable()
    const items = value.items.map(item)
    if (new Set(items.map(row => row.id)).size !== items.length) throw unavailable()
    return { items, next_cursor: value.next_cursor as string | null }
  },
  async unreadCount(signal) {
    const value = await request({ action: 'unread' }, signal)
    if (!object(value) || !Number.isSafeInteger(value.unread_count) ||
        (value.unread_count as number) < 0) throw unavailable()
    return value.unread_count as number
  },
  async markRead(id, signal) {
    if (!uuid.test(id)) throw unavailable()
    await request({ action: 'read', id }, signal)
  },
  async getPreferences(signal) {
    return preferences(await request({ action: 'preferences' }, signal))
  },
  async savePreferences(channels, signal) {
    if (typeof channels.email_enabled !== 'boolean' ||
        typeof channels.in_app_enabled !== 'boolean') throw unavailable()
    return preferences(await request({
      action: 'save_preferences', email_enabled: channels.email_enabled,
      in_app_enabled: channels.in_app_enabled,
    }, signal))
  },
}
