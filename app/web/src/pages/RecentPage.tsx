import { useEffect, useState } from 'react'
import type { ConversationList } from '../chat/useConversationList'
import { groupByDate } from '../services/conversationApi'
import type { ConversationSummary } from '../services/conversationApi'
import '../styles/recent.css'

// The full list of saved chats; it shares its list state with the chat history panel.
export default function RecentPage({ list, onNewChat }: {
  list: ConversationList
  onNewChat: () => void
}) {
  const [confirming, setConfirming] = useState<string>()
  const { refresh, items, nextOffset, load, more, removing, notice } = list
  // Opening the page always shows the latest list.
  useEffect(() => { void refresh() }, [refresh])

  async function remove(item: ConversationSummary) {
    await list.remove(item)
    setConfirming(undefined)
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

      {(load.status === 'loading' || load.status === 'idle') && (
        <ul className="recent-skeleton" aria-label="Loading your chats" aria-busy="true">
          {[0, 1, 2, 3].map(index => <li key={index} />)}
        </ul>
      )}

      {load.status === 'error' && (
        <div className="recent-state">
          <h2>{load.kind === 'missing' ? 'Chat history is coming soon' : 'We couldn’t load your chats'}</h2>
          <p>{load.kind === 'missing' ? 'Saved chats will appear here once history is enabled on the server.' : load.message}</p>
          {load.kind === 'unavailable' && <button type="button" onClick={() => void refresh()}>Try again</button>}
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
        <button type="button" className="recent-more" disabled={more} onClick={list.loadMore}>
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
