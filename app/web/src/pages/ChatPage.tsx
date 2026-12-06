import type { Conversation } from '../chat/useConversation'
import { AssistantComposer } from '../components/chat/AssistantComposer'
import { AssistantThread } from '../components/chat/AssistantThread'
import '../styles/chat.css'

export default function ChatPage({ conversation }: { conversation: Conversation }) {
  // A new chat centres the welcome and the input box together.
  const empty = !conversation.messages.length && !conversation.openedId && !conversation.partial
  return (
    <section className={`chat-page${empty ? ' empty' : ''}`} aria-label="Conversation">
      <h1 className="sr-only">Your conversation</h1>
      <AssistantThread conversation={conversation} />
      <div className="chat-bottom">
        <AssistantComposer conversation={conversation} />
        <p className="guidance-disclaimer">
          GovAI can make mistakes. Verify important details with the relevant government office.
        </p>
      </div>
    </section>
  )
}
