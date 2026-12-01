import { useMemo, useState } from 'react'
import { useConversation } from '../chat/useConversation'
import ChatPage from '../pages/ChatPage'
import { createChatPreviewService } from './chatPreviewService'
import '../styles/application.css'
import '../styles/chat.css'
import './chatPreview.css'

// Presentation preview only: App mounts it outside AuthProvider in development.

export default function ChatPreview() {
  const [outcome, setOutcome] = useState<'success' | 'error' | 'empty' | 'stream' | 'interrupted'>('success')
  const service = useMemo(() => createChatPreviewService(outcome), [outcome])
  const conversation = useConversation(service)

  return (
    <div className="development-chat-preview">
      <aside className="development-preview-notice" aria-label="Development preview notice">
        <strong>Development-only synthetic chat preview</strong>
        <p>
          No authenticated session, backend requests or real AI responses.
          Reload clears the conversation.
        </p>
        <label htmlFor="preview-result">Fixture result </label>
        <select
          id="preview-result"
          value={outcome}
          disabled={conversation.status === 'pending'}
          onChange={event => { const value = event.target.value; setOutcome(value === 'stream' || value === 'interrupted' || value === 'error' || value === 'empty' ? value : 'success') }}
        >
          <option value="success">Synthetic reply</option>
          <option value="error">Synthetic error</option>
          <option value="empty">Synthetic empty response</option>
          <option value="stream">Synthetic streaming reply</option>
          <option value="interrupted">Synthetic interrupted stream</option>
        </select>
        {' '}<button type="button" className="chat-new" onClick={conversation.reset}>New chat</button>
        {' '}<a href="/login">Go to login</a>
      </aside>
      <main className="application-content chat-content">
        <ChatPage conversation={conversation} />
      </main>
    </div>
  )
}
