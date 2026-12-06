import { useEffect, useRef } from 'react'
import type { ReactNode } from 'react'
import { useAui } from '@assistant-ui/react'
import type { Conversation } from '../chat/useConversation'
import { AssistantComposer } from '../components/chat/AssistantComposer'

// Outline icons drawn in the current text colour, so each chip can tint its own.
const icons: Record<string, ReactNode> = {
  search: <><circle cx="11" cy="11" r="6.5" /><path d="m20 20-4.2-4.2" /></>,
  status: <><path d="M14 3H7a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V8Z" /><path d="M14 3v5h5M9 13h6M9 17h6" /></>,
  documents: <><rect x="3" y="5" width="18" height="14" rx="2" /><circle cx="9" cy="11" r="2" /><path d="M6 16c.6-1.4 1.7-2 3-2s2.4.6 3 2M14 10h4M14 14h3" /></>,
}

const quickActions = [
  ['search', 'Find a service', 'Which government service do I need to '],
  ['status', 'Check application status', 'How can I check the status of my '],
  ['documents', 'Required documents', 'What documents do I need for '],
] as const

export default function HomePage({ conversation, onOpenChat }: {
  conversation: Conversation
  onOpenChat: () => void
}) {
  const aui = useAui()
  // A question sent from Home continues on the chat page.
  const sent = useRef(conversation.messages.length)
  const { messages } = conversation
  useEffect(() => {
    if (messages.length > sent.current && messages.at(-1)?.sender === 'citizen') onOpenChat()
    sent.current = messages.length
  }, [messages, onOpenChat])
  return (
    <>
      <div className="home-hero">
        <p className="home-badge">
          <svg viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
            <path d="M3 9.5 12 4l9 5.5M5 10v8M9.5 10v8M14.5 10v8M19 10v8M3 20.5h18" />
          </svg>
          <strong>GovAI</strong>
          <span className="home-badge-divider" aria-hidden="true" />
          Government Services Assistant
        </p>
        <h1>
          How can I{' '}
          <span className="home-highlight">
            help you
            <svg viewBox="0 0 120 12" preserveAspectRatio="none" aria-hidden="true">
              <path d="M2 9C30 3 78 2 118 7" fill="none" stroke="currentColor" strokeWidth="3" strokeLinecap="round" />
            </svg>
          </span>{' '}
          today?
        </h1>
        <p className="home-subtitle">Ask about any government service in Sri Lanka — documents, applications, fees and more.</p>
      </div>
      <div className="home-chat-entry">
        <AssistantComposer conversation={conversation} />
        <p className="guidance-disclaimer">
          GovAI can make mistakes. Check important details with the relevant government office.
        </p>
      </div>
      {conversation.error && <p role="alert">{conversation.error.message}</p>}
      {conversation.messages.length > 0 && (
        <a className="home-continue" href="/app/chat">Continue your conversation</a>
      )}
      <div className="suggestion-previews" aria-label="Quick actions">
        {quickActions.map(([icon, label, prompt]) => (
          <button
            type="button"
            className={`suggestion-preview ${icon}`}
            key={icon}
            onClick={() => {
              // Fill the input so the citizen can finish the question before sending.
              aui.composer.setText(prompt)
              requestAnimationFrame(() => {
                const input = document.getElementById('chat-message') as HTMLTextAreaElement | null
                input?.focus()
                input?.setSelectionRange(prompt.length, prompt.length)
              })
            }}
          >
            <svg viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
              {icons[icon]}
            </svg>
            {label}
          </button>
        ))}
      </div>
    </>
  )
}
