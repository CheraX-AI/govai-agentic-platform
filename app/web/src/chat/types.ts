import type { ChatReply, ChatSource } from '../services/chatApi'
import type { MessagePresentation } from '../services/messageTemplates'

export type SourceReference = ChatSource

export type Message = {
  id: string
  sender: 'citizen' | 'ai'
  text: string
  createdAt: number
  sources?: SourceReference[]
  presentation?: MessagePresentation
}

// The UI accepts either the existing gateway service or an explicitly injected fixture.
// conversationId is the app's ID for the chat; messageId is the same on every retry of one question.

export type ChatService = (
  message: string,
  signal: AbortSignal,
  conversationId?: string,
  messageId?: string,
  onText?: (text: string) => void,
) => Promise<ChatReply>

export function safeSourceUrl(value: string): string | undefined {
  try {
    const url = new URL(value)
    return url.protocol === 'https:' && !!url.hostname && !url.username && !url.password
      ? url.href
      : undefined
  } catch {
    return undefined
  }
}
