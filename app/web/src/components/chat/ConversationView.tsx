import { useLayoutEffect, useRef, useState } from 'react'
import type { Conversation } from '../../chat/useConversation'
import { ChatMessage } from './ChatMessage'

export function ConversationView({ conversation }: { conversation: Conversation }) {
  const viewport = useRef<HTMLDivElement>(null)
  const following = useRef(true)
  const [latest, setLatest] = useState(false)
  const previousCitizen = useRef<string | undefined>(undefined)
  const previousFirst = useRef<string | undefined>(undefined)
  const previousHeight = useRef(0)
  const { history } = conversation

  useLayoutEffect(() => {
    const node = viewport.current
    if (!node) return
    const first = conversation.messages[0]?.id
    const prepended = previousFirst.current !== undefined && first !== previousFirst.current &&
      conversation.messages.some(message => message.id === previousFirst.current)
    previousFirst.current = first
    const height = previousHeight.current
    previousHeight.current = node.scrollHeight

    // Earlier messages loaded above: keep the reader where they were.

    if (prepended) {
      node.scrollTop += node.scrollHeight - height
      return
    }
    const citizen = conversation.messages
      .filter(message => message.sender === 'citizen')
      .at(-1)?.id
    const ownSend = citizen !== previousCitizen.current
    previousCitizen.current = citizen

    // Reveal your own send, but do not drag you away from older messages for a reply.

    if (following.current || ownSend || !conversation.messages.length) {
      node.scrollTop = node.scrollHeight
      following.current = true
      setLatest(false)
    } else setLatest(true)
  }, [conversation.messages, conversation.status, conversation.partial])

  return (
    <div className="conversation-wrapper">
      <div
        ref={viewport}
        className="conversation-scroll"
        role="region"
        aria-label="Conversation messages"
        tabIndex={0}
        onScroll={event => {
          const node = event.currentTarget
          following.current = node.scrollHeight - node.scrollTop - node.clientHeight < 80
          if (following.current) setLatest(false)
        }}
      >
        <div className="conversation-column">
        {conversation.openedId && history.nextBefore !== undefined && (
          <button type="button" className="chat-earlier" disabled={history.status === 'loading'} onClick={conversation.loadEarlier}>
            {history.status === 'loading' ? 'Loading…' : 'Load earlier messages'}
          </button>
        )}
        {conversation.openedId && history.status === 'error' && (
          <div className="chat-error">
            <p role="alert">{history.message}</p>
            <button type="button" onClick={conversation.loadEarlier}>Try again</button>
          </div>
        )}
        {!conversation.messages.length ? (
          conversation.openedId ? (
            history.status === 'loading' && <p className="chat-history-loading" role="status">Loading your chat…</p>
          ) : (
            <div className="chat-welcome">
              <h2>How can I help you today?</h2>
              <p>
                Ask a question about government services in your own words.
              </p>
            </div>
          )
        ) : <p className="chat-date">{dayLabel(conversation.messages[0].createdAt)}</p>}
        {conversation.messages.map(message => <ChatMessage key={message.id} message={message} />)}
        {conversation.partial && <section className="chat-partial" aria-label="Incomplete GovAI response">
          <p>{conversation.status === 'pending' ? 'Response in progress — not yet complete' : conversation.status === 'cancelled' ? 'Stopped — incomplete' : 'Incomplete response — generation did not finish'}</p>
          <div style={{ whiteSpace: 'pre-wrap', overflowWrap: 'anywhere' }}>{conversation.partial}</div>
        </section>}
        <div className="chat-feedback" role="status">
          {conversation.status === 'pending'
            ? <span className="chat-typing"><span className="chat-typing-dots" aria-hidden="true">•••</span>GovAI is preparing a response…</span>
            : conversation.status === 'success'
              ? 'Reply received.'
              : conversation.status === 'cancelled'
                ? 'Response stopped. Any partial answer is incomplete.'
                : ''}
        </div>
        {conversation.status === 'cancelled' && conversation.canRetry && <div className="chat-error">
          <p>Your question is kept. Retrying sends it again; the earlier request may already have been processed.</p>
          <button type="button" aria-label="Retry stopped response" onClick={conversation.retry}>Retry response</button>
        </div>}
        {conversation.error && (
          <div className="chat-error">
            <p role="alert">{conversation.error.message}</p>
            {conversation.canRetry && (
              <><p className="chat-retry-note">Your question is kept. Retrying sends it again; the earlier request may already have been processed.</p><button type="button" aria-label="Retry failed response" onClick={conversation.retry}>Retry response</button></>
            )}
          </div>
        )}
        </div>
      </div>
      {latest && (
        <button
          type="button"
          className="chat-latest"
          onClick={() => {
            const node = viewport.current
            if (node) node.scrollTop = node.scrollHeight
            following.current = true
            setLatest(false)
            node?.focus()
          }}
        >
          Latest message
        </button>
      )}
    </div>
  )
}

// Today, Yesterday, or the date the chat started.
function dayLabel(time: number) {
  const start = new Date()
  start.setHours(0, 0, 0, 0)
  if (time >= start.getTime()) return 'Today'
  if (time >= start.getTime() - 86_400_000) return 'Yesterday'
  return new Date(time).toLocaleDateString('en', { day: 'numeric', month: 'long', year: 'numeric' })
}
