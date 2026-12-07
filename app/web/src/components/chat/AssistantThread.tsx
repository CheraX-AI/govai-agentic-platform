// The scrolling message thread: saved history, messages, progress, errors and retry.
import { useLayoutEffect, useRef, useState } from 'react'
import { ThreadPrimitive, useAuiState } from '@assistant-ui/react'
import { strings } from '../../chat/strings'
import type { Conversation } from '../../chat/useConversation'
import { AssistantMessage, UserMessage } from './AssistantMessage'
import '../../styles/chatProgress.css'

const components = { UserMessage, AssistantMessage }

export function AssistantThread({ conversation }: { conversation: Conversation }) {
  const viewport = useRef<HTMLDivElement>(null)
  const following = useRef(true)
  const [latest, setLatest] = useState(false)
  const previousCitizen = useRef<string | undefined>(undefined)
  const previousFirst = useRef<string | undefined>(undefined)
  const previousHeight = useRef(0)
  const { history, messages } = conversation
  const hasEarlier = useAuiState(state => state.thread.hasEarlier)
  const loadingEarlier = useAuiState(state => state.thread.isLoadingEarlier)
  // The runtime renders its messages a moment after the conversation changes, so scroll after both.
  const rendered = useAuiState(state => state.thread.messages)

  useLayoutEffect(() => {
    const node = viewport.current
    if (!node) return
    const first = messages[0]?.id
    const prepended = previousFirst.current !== undefined && first !== previousFirst.current &&
      messages.some(message => message.id === previousFirst.current)
    previousFirst.current = first
    const height = previousHeight.current
    previousHeight.current = node.scrollHeight

    // Earlier messages loaded above: keep the reader where they were.
    if (prepended) {
      node.scrollTop += node.scrollHeight - height
      return
    }
    const citizen = messages.findLast(message => message.sender === 'citizen')?.id
    const ownSend = citizen !== previousCitizen.current
    previousCitizen.current = citizen

    // Reveal your own send, but do not drag you away from older messages for a reply.
    if (following.current || ownSend || !messages.length) {
      node.scrollTop = node.scrollHeight
      following.current = true
      setLatest(false)
    } else setLatest(true)
  }, [messages, rendered, conversation.status, conversation.partial])

  return (
    <div className="conversation-wrapper">
      <div
        ref={viewport}
        className="conversation-scroll"
        role="region"
        aria-label={strings.messages}
        tabIndex={0}
        onScroll={event => {
          const node = event.currentTarget
          following.current = node.scrollHeight - node.scrollTop - node.clientHeight < 80
          if (following.current) setLatest(false)
        }}
      >
        <div className="conversation-column">
          {hasEarlier && (
            <ThreadPrimitive.LoadEarlier className="chat-earlier">
              {loadingEarlier || history.status === 'loading' ? strings.loading : strings.loadEarlier}
            </ThreadPrimitive.LoadEarlier>
          )}
          {conversation.openedId && history.status === 'error' && (
            <div className="chat-error">
              <p role="alert">{history.message}</p>
              {history.kind !== 'gone' && <button type="button" onClick={() => void conversation.loadEarlier()}>{strings.tryAgain}</button>}
            </div>
          )}
          {!messages.length ? (
            conversation.openedId ? (
              history.status === 'loading' && <p className="chat-history-loading" role="status">{strings.loadingChat}</p>
            ) : (
              <div className="chat-welcome">
                <h2>{strings.welcomeTitle}</h2>
                <p>{strings.welcomeText}</p>
              </div>
            )
          ) : <p className="chat-date">{dayLabel(messages[0].createdAt)}</p>}
          <ThreadPrimitive.Messages components={components} />
          <div className="chat-feedback" role="status">
            {conversation.status === 'pending'
              ? <><span className="chat-typing" aria-hidden="true"><span /><span /><span /></span><span className="sr-only">{strings.preparing}</span></>
              : conversation.status === 'success' ? <span className="sr-only">{strings.received}</span>
                : conversation.status === 'cancelled' ? strings.stopped : ''}
          </div>
          {conversation.status === 'cancelled' && conversation.canRetry && (
            <div className="chat-error">
              <p className="sr-only">{strings.retryNote}</p>
              <RetryButton label={strings.retryStopped} onRetry={conversation.retry} />
            </div>
          )}
          {conversation.error && (
            <div className="chat-error">
              <svg className="chat-error-icon" viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" aria-hidden="true">
                <circle cx="12" cy="12" r="9" /><path d="M12 8v5M12 16h.01" />
              </svg>
              <p role="alert">{conversation.error.message}</p>
              {conversation.canRetry && (
                <>
                  <p className="sr-only">{strings.retryNote}</p>
                  <RetryButton label={strings.retryFailed} onRetry={conversation.retry} />
                </>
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
          {strings.latest}
        </button>
      )}
    </div>
  )
}

// Today, Yesterday, or the date the chat started.
function dayLabel(time: number) {
  const start = new Date()
  start.setHours(0, 0, 0, 0)
  if (time >= start.getTime()) return strings.today
  if (time >= start.getTime() - 86_400_000) return strings.yesterday
  return new Date(time).toLocaleDateString('en', { day: 'numeric', month: 'long', year: 'numeric' })
}

// Compact retry control: a circular-arrow icon and a short label.
function RetryButton({ label, onRetry }: { label: string; onRetry: () => void }) {
  return (
    <button type="button" className="chat-retry" aria-label={label} onClick={onRetry}>
      <svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
        <path d="M20 11a8 8 0 1 0-2.3 5.7M20 4v7h-7" />
      </svg>
      {strings.retry}
    </button>
  )
}
