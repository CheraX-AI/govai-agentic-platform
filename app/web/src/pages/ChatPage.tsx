import { useState } from 'react'
import { useAuth } from '../auth/AuthContext'
import type { Conversation } from '../chat/useConversation'
import { AssistantComposer } from '../components/chat/AssistantComposer'
import { AssistantThread } from '../components/chat/AssistantThread'
import { ChoicePopup } from '../components/chat/ChoicePopup'
import { ChatDocumentUpload } from '../components/chat/ChatDocumentUpload'
import '../styles/chat.css'
import '../styles/wallet.css'

export default function ChatPage({ conversation }: { conversation: Conversation }) {
  // A new chat centres the welcome and the input box together.
  const { retry } = useAuth()
  const [attaching, setAttaching] = useState(false)
  const empty = !conversation.messages.length && !conversation.openedId && !conversation.partial
  return (
    <section className={`chat-page${empty ? ' empty' : ''}`} aria-label="Conversation">
      <h1 className="sr-only">Your conversation</h1>
      <AssistantThread conversation={conversation} />
      <div className="chat-bottom">
        <ChatDocumentUpload conversation={conversation} open={attaching} onClose={() => setAttaching(false)}
          onSessionRejected={() => { void retry({ background: true }) }} />
        <ChoicePopup />
        <AssistantComposer conversation={conversation} onAttach={() => setAttaching(true)} />
        <p className="guidance-disclaimer">
          GovAI can make mistakes. Verify important details with the relevant government office.
        </p>
      </div>
    </section>
  )
}
