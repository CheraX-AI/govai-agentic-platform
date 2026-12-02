import type { Message } from '../../chat/types'
import { MessageTemplates } from './MessageTemplates'

export function ChatMessage({ message }: { message: Message }) {
  return (
    <article
      className={`chat-message ${message.sender}`}
      aria-label={`${message.sender === 'citizen' ? 'You' : 'GovAI reply'} message`}
    >
      <div className="message-meta">
        <strong>{message.sender === 'citizen' ? 'You' : 'GovAI'}</strong>
        <time dateTime={new Date(message.createdAt).toISOString()}>
          {new Date(message.createdAt).toLocaleTimeString([], {
            hour: '2-digit',
            minute: '2-digit',
          })}
        </time>
      </div>

      {message.sender === 'ai' ? (
        <MessageTemplates answer={message.text} presentation={message.presentation} sources={message.sources} />
      ) : <div className="message-bubble">{message.text}</div>}
    </article>
  )
}
