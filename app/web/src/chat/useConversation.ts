import { useCallback, useEffect, useRef, useState } from 'react'
import { sendChat, ChatError, MAX_MESSAGE_CHARS } from '../services/chatApi'
import { createConversationIdTracker } from './conversationId'
import { askWithRetries } from './retry'
import type { ChatService, Message } from './types'

// Owns only in-memory UI state. The default uses the existing real gateway;
// the isolated development preview explicitly supplies its synthetic service.

export function useConversation(
  service: ChatService = sendChat,
  onSessionRejected?: () => void,
) {
  const [messages, setMessages] = useState<Message[]>([])
  const [draft, setDraft] = useState('')
  const [status, setStatus] = useState<
    'idle' | 'pending' | 'success' | 'error' | 'cancelled'
  >('idle')
  const [error, setError] = useState<ChatError | null>(null)
  const [canRetry, setCanRetry] = useState(false)
  const active = useRef<AbortController | null>(null)
  const failed = useRef<Message | null>(null)

  // The backend conversation ID: hidden, kept for later messages, cleared with the chat.
  const [conversationId] = useState(createConversationIdTracker)

  useEffect(() => () => {
    active.current?.abort()
    active.current = null
  }, [service])

  const cancel = useCallback(() => {
    active.current?.abort()
    active.current = null
    failed.current = null
    setStatus('cancelled')
    setError(null)
    setCanRetry(false)
  }, [])

  // New Chat, logout and a change of user all reset; the next message starts a new conversation.

  const reset = useCallback(() => {
    active.current?.abort()
    active.current = null
    failed.current = null
    conversationId.clear()
    setMessages([])
    setDraft('')
    setStatus('idle')
    setError(null)
    setCanRetry(false)
  }, [conversationId])

  async function request(message: Message) {
    const controller = new AbortController()

    // This ref also blocks duplicate submissions before React publishes pending state.

    active.current = controller
    failed.current = null
    setStatus('pending')
    setError(null)
    setCanRetry(false)

    try {

      // The backend accepts one message, not the local transcript. The citizen message's ID is its
      // message ID, so a retry of it is answered once; the chat's ID is created with the first message.

      const snapshot = conversationId.snapshot()
      const id = conversationId.ensure()
      // A lost reply is asked again once and an answer still being made is collected, always with the same message ID
      const reply = await askWithRetries(
        () => service(message.text, controller.signal, id, message.id),
        controller.signal,
        () => active.current === controller,
      )
      if (reply === undefined) return

      // Cancellation/reset may win even when a service resolves after being aborted.

      if (controller.signal.aborted || active.current !== controller) return
      if (!conversationId.save(snapshot, reply.conversationId)) return
      setMessages(previous => [
        ...previous,
        {
          id: crypto.randomUUID(),
          sender: 'ai',
          text: reply.answer,
          sources: reply.sources,
          createdAt: Date.now(),
        },
      ])
      setStatus('success')
    } catch (caught) {
      if (controller.signal.aborted || active.current !== controller) return
      const next = caught instanceof ChatError
        ? caught
        : new ChatError(503, 'Chat is temporarily unavailable. Your messages are still here.')
      failed.current = [400, 401, 403, 413].includes(next.status) ? null : message
      setCanRetry(failed.current !== null)

      // A rejected session or an unknown conversation must not reuse the ID; a
      // retry then starts a new conversation instead of failing again.

      if (next.status === 401 || next.status === 404) conversationId.clear()
      setError(next)
      setStatus('error')
      if (next.status === 401) onSessionRejected?.()
    } finally {
      if (active.current === controller) active.current = null
    }
  }

  function submit(text = draft) {
    if (active.current) return false
    const value = text.trim()
    if (
      !value ||
      Array.from(value).length > MAX_MESSAGE_CHARS ||
      new TextEncoder().encode(JSON.stringify({ message: value, conversation_id: conversationId.current() })).length > 16384
    ) {
      setError(new ChatError(
        400,
        `Enter a question of at most ${MAX_MESSAGE_CHARS.toLocaleString('en')} characters.`,
      ))
      return false
    }
    const message: Message = {
      id: crypto.randomUUID(),
      sender: 'citizen',
      text: value,
      createdAt: Date.now(),
    }
    setMessages(previous => [...previous, message])
    setDraft('')
    void request(message)
    return true
  }

  // Retrying resends the existing turn with the same message ID, so the backend answers it once.

  function retry() {
    if (!active.current && failed.current) void request(failed.current)
  }

  return { messages, draft, setDraft, status, error, submit, retry, canRetry, cancel, reset }
}

export type Conversation = ReturnType<typeof useConversation>
