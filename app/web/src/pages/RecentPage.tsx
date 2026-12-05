import { useCallback, useEffect, useRef, useState } from 'react'
import {
  deleteConversation, groupByDate, HistoryError, listConversations,
} from '../services/conversationApi'
import type { ConversationSummary } from '../services/conversationApi'
import '../styles/recent.css'

type Load = { status: 'loading' | 'ready' | 'error'; message?: string; missing?: boolean }

export default function RecentPage({ onNewChat, onSessionRejected }: {
  onNewChat: () => void
  onSessionRejected?: () => void
}) {
  const [items, setItems] = useState<ConversationSummary[]>([])
  const [nextOffset, setNextOffset] = useState<number>()
  const [load, setLoad] = useState<Load>({ status: 'loading' })
  const [more, setMore] = useState(false)
  const [confirming, setConfirming] = useState<string>()
  const [removing, setRemoving] = useState<string>()
  const [notice, setNotice] = useState('')
  const controller = useRef<AbortController | null>(null)
  const rejected = useRef(onSessionRejected)
  useEffect(() => { rejected.current = onSessionRejected }, [onSessionRejected])

  const failed = useCallback((caught: unknown) => {
    if (caught instanceof HistoryError && caught.kind === 'session') rejected.current?.()
    return caught instanceof Error ? caught.message : 'Chat history is unavailable. Please try again later.'
  }, [])

  const fetchPage = useCallback(async (offset: number) => {
    controller.current?.abort()
    const current = new AbortController()
    controller.current = current
    if (offset === 0) setLoad({ status: 'loading' })
    else setMore(true)
    try {
      const page = await listConversations(current.signal, offset)
      if (controller.current !== current) return
      setItems(previous => {
        const known = new Set(offset === 0 ? [] : previous.map(item => item.id))
        return [...(offset === 0 ? [] : previous), ...page.conversations.filter(item => !known.has(item.id))]
      })
      setNextOffset(page.nextOffset)
      setLoad({ status: 'ready' })
    } catch (caught) {
      if (controller.current !== current || current.signal.aborted) return
      if (offset === 0) setLoad({ status: 'error', message: failed(caught), missing: caught instanceof HistoryError && caught.kind === 'missing' })
      else setNotice(failed(caught))
    } finally {
      if (controller.current === current) { controller.current = null; setMore(false) }
    }
  }, [failed])

  useEffect(() => {
    // Loading starts after mount, so the first state change is not synchronous within the effect.
    const timer = setTimeout(() => void fetchPage(0))
    return () => { clearTimeout(timer); controller.current?.abort() }
  }, [fetchPage])

  async function remove(item: ConversationSummary) {
    setRemoving(item.id)
    setNotice('')
    try {
      await deleteConversation(item.id, AbortSignal.timeout(15_000))
      setItems(previous => previous.filter(entry => entry.id !== item.id))
      setNextOffset(previous => previous === undefined ? undefined : Math.max(0, previous - 1))
      setNotice(`Deleted “${item.title}”.`)
    } catch (caught) {
      setNotice(failed(caught))
    } finally {
      setRemoving(undefined)
      setConfirming(undefined)
    }
  }

  return (
    <section className="recent-page" aria-labelledby="recent-heading">
      <header className="recent-heading">
        <div>
          <h1 id="recent-heading">Recent chats</h1>
          <p>Every chat you start is saved here. Open one to continue where you left off.</p>
        </div>
        <button type="button" className="recent-new" onClick={onNewChat}>New chat</button>
      </header>
      <p className="recent-notice" role="status">{notice}</p>

      {load.status === 'loading' && (
        <ul className="recent-skeleton" aria-label="Loading your chats" aria-busy="true">
          {[0, 1, 2, 3].map(index => <li key={index} />)}
        </ul>
      )}

      {load.status === 'error' && (
        <div className="recent-state">
          <h2>{load.missing ? 'Chat history is coming soon' : 'We couldn’t load your chats'}</h2>
          <p>{load.missing ? 'Saved chats will appear here once history is enabled on the server.' : load.message}</p>
          {!load.missing && <button type="button" onClick={() => void fetchPage(0)}>Try again</button>}
        </div>
      )}

      {load.status === 'ready' && !items.length && (
        <div className="recent-state">
          <h2>No chats yet</h2>
          <p>Ask GovAI a question and the chat will appear here.</p>
          <button type="button" onClick={onNewChat}>Start a chat</button>
        </div>
      )}

      {load.status === 'ready' && groupByDate(items).map(group => (
        <section className="recent-group" key={group.label} aria-label={group.label}>
          <h2>{group.label}</h2>
          <ul>
            {group.items.map(item => (
              <li key={item.id} className={confirming === item.id ? 'confirming' : undefined}>
                <a href={`/app/chat?c=${item.id}`}>
                  <span className="recent-title">{item.title}</span>
                  <time dateTime={new Date(item.lastTurnAt).toISOString()}>{timeLabel(item.lastTurnAt)}</time>
                </a>
                {confirming === item.id ? (
                  <span className="recent-confirm">
                    <span>Delete this chat?</span>
                    <button type="button" className="danger" disabled={removing === item.id} onClick={() => void remove(item)}>
                      {removing === item.id ? 'Deleting…' : 'Delete'}
                    </button>
                    <button type="button" disabled={removing === item.id} onClick={() => setConfirming(undefined)}>Cancel</button>
                  </span>
                ) : (
                  <button type="button" className="recent-delete" aria-label={`Delete “${item.title}”`} title="Delete chat" onClick={() => setConfirming(item.id)}>
                    <svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                      <path d="M4 7h16M10 11v6M14 11v6M6 7l1 12a2 2 0 0 0 2 2h6a2 2 0 0 0 2-2l1-12M9 7V4h6v3" />
                    </svg>
                  </button>
                )}
              </li>
            ))}
          </ul>
        </section>
      ))}

      {load.status === 'ready' && nextOffset !== undefined && (
        <button type="button" className="recent-more" disabled={more} onClick={() => void fetchPage(nextOffset)}>
          {more ? 'Loading…' : 'Show more chats'}
        </button>
      )}
    </section>
  )
}

// Time today, weekday this week, otherwise the date.
function timeLabel(time: number) {
  const date = new Date(time)
  const age = Date.now() - time
  if (age < 86_400_000 && date.getDate() === new Date().getDate()) {
    return date.toLocaleTimeString('en', { hour: 'numeric', minute: '2-digit' })
  }
  if (age < 7 * 86_400_000) return date.toLocaleDateString('en', { weekday: 'long' })
  return date.toLocaleDateString('en', { day: 'numeric', month: 'short', year: 'numeric' })
}
