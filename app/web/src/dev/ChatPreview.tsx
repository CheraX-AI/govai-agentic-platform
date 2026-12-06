import { useMemo, useState } from 'react'
import { AssistantRuntimeProvider } from '@assistant-ui/react'
import { useGovRuntime } from '../chat/assistant/runtime'
import { useConversation } from '../chat/useConversation'
import { useConversationList } from '../chat/useConversationList'
import ChatPage from '../pages/ChatPage'
import { blockFixtures, createChatPreviewService, isPreviewOutcome } from './chatPreviewService'
import type { PreviewOutcome } from './chatPreviewService'
import { createHistoryPreviewService } from './historyPreviewService'
import '../styles/application.css'
import '../styles/chat.css'
// Same light and dark tokens as the signed-in app.
import '../styles/theme-dark.css'
import './chatPreview.css'

// Presentation preview only: App mounts it outside AuthProvider in development.

export default function ChatPreview() {
  const [outcome, setOutcome] = useState<PreviewOutcome>('success')
  const service = useMemo(() => createChatPreviewService(outcome), [outcome])
  const [history] = useState(createHistoryPreviewService)
  const list = useConversationList(history)
  const conversation = useConversation(service, undefined, {
    loadTurns: history.loadTurns,
    onAnswered: answered => list.insert(answered.conversationId, answered.question, answered.at),
    onGone: id => list.forget(id),
  })
  const runtime = useGovRuntime(conversation)

  return (
    <AssistantRuntimeProvider runtime={runtime}>
      <div className="application-layout development-chat-preview">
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
            onChange={event => { const value = event.target.value; setOutcome(isPreviewOutcome(value) ? value : 'success') }}
          >
            <option value="success">Synthetic reply</option>
            <option value="error">Synthetic error</option>
            <option value="empty">Synthetic empty response</option>
            <option value="stream">Synthetic streaming reply</option>
            <option value="interrupted">Synthetic interrupted stream</option>
            {Object.keys(blockFixtures).map(name => <option key={name} value={`blocks:${name}`}>Blocks: {name}</option>)}
          </select>
          {' '}<button type="button" className="chat-new" onClick={conversation.reset}>New chat</button>
          {' '}<a href="/login">Go to login</a>
        </aside>
        <main className="application-content chat-content">
          <ChatPage conversation={conversation} />
        </main>
      </div>
    </AssistantRuntimeProvider>
  )
}
