import { useCallback, useEffect, useRef, useState } from 'react'
import { sendChat, ChatError, MAX_MESSAGE_CHARS } from '../services/chatApi'
import { HistoryError, loadTurns as loadSavedTurns } from '../services/conversationApi'
import type { SavedTurn } from '../services/conversationApi'
import { createConversationIdTracker } from './conversationId'
import { askWithRetries } from './retry'
import type { ChatService, Message } from './types'

// Owns only in-memory UI state. The default uses the existing real gateway;
// the isolated development preview explicitly supplies its synthetic service.

export type ConversationOptions = {
  // Reads a saved chat's turns; the preview injects fixtures.
  loadTurns?: typeof loadSavedTurns
  // Told when an answer is saved, so the history list can show the chat.
  onAnswered?: (answered: { conversationId: string; question: string; at: number }) => void
  // Told when a saved chat turns out to be deleted or not this user's.
  onGone?: (conversationId: string) => void
}

export function useConversation(
  service: ChatService = sendChat,
  onSessionRejected?: () => void,
  options: ConversationOptions = {},
) {
  const [messages, setMessages] = useState<Message[]>([])
  const [partial, setPartial] = useState('')
  const [status, setStatus] = useState<
    'idle' | 'pending' | 'success' | 'empty' | 'error' | 'cancelled'
  >('idle')
  const [error, setError] = useState<ChatError | null>(null)
  const [canRetry, setCanRetry] = useState(false)
  const active = useRef<AbortController | null>(null)
  const failed = useRef<Message | null>(null)
  // A saved chat being opened (or its earlier messages loading); nextBefore pages further back.
  const [openedId, setOpenedId] = useState<string>()
  const [history, setHistory] = useState<{ status: 'idle' | 'loading' | 'error'; message?: string; kind?: HistoryError['kind']; nextBefore?: number }>({ status: 'idle' })
  const loading = useRef<AbortController | null>(null)
  const rejected = useRef(onSessionRejected)
  useEffect(() => { rejected.current = onSessionRejected }, [onSessionRejected])
  const settings = useRef(options)
  useEffect(() => { settings.current = options })
  // The open chat's ID once known (opened or answered), for highlighting it in history.
  const [activeId, setActiveId] = useState<string>()
  // Counts resets, so the composer can clear its text with the chat.
  const [resets, setResets] = useState(0)

  // The backend conversation ID: hidden, kept for later messages, cleared with the chat.
  const [conversationId] = useState(createConversationIdTracker)

  useEffect(() => () => {
    active.current?.abort()
    active.current = null
  }, [service])

  const cancel = useCallback(() => {
    if (!active.current) return
    active.current.abort()
    active.current = null
    setStatus('cancelled')
    setError(null)
    setCanRetry(failed.current !== null)
  }, [])

  // New Chat, logout and a change of user all reset; the next message starts a new conversation.

  const reset = useCallback(() => {
    active.current?.abort()
    active.current = null
    loading.current?.abort()
    loading.current = null
    failed.current = null
    conversationId.clear()
    setMessages([])
    setPartial('')
    setStatus('idle')
    setError(null)
    setCanRetry(false)
    setOpenedId(undefined)
    setActiveId(undefined)
    setHistory({ status: 'idle' })
    setResets(count => count + 1)
  }, [conversationId])

  // Loads one page of a saved chat; the first page replaces the view, later pages go above it.
  const fetchTurns = useCallback(async (id: string, before?: number) => {
    loading.current?.abort()
    const controller = new AbortController()
    loading.current = controller
    setHistory(previous => ({ ...previous, status: 'loading', message: undefined, kind: undefined }))
    try {
      const page = await (settings.current.loadTurns ?? loadSavedTurns)(id, controller.signal, before)
      if (loading.current !== controller) return
      const saved = savedMessages(page.turns)
      setMessages(previous => before === undefined ? saved : [...saved, ...previous])
      setHistory({ status: 'idle', nextBefore: page.nextBefore })
    } catch (caught) {
      if (loading.current !== controller || controller.signal.aborted) return
      const kind = caught instanceof HistoryError ? caught.kind : undefined
      setHistory(previous => ({ ...previous, status: 'error', kind, message: caught instanceof Error ? caught.message : 'Unable to load this chat.' }))
      if (kind === 'gone') settings.current.onGone?.(id)
      if (caught instanceof HistoryError && caught.kind === 'session') rejected.current?.()
    } finally {
      if (loading.current === controller) loading.current = null
    }
  }, [])

  // Opens a saved chat; new questions continue it.
  const open = useCallback((id: string) => {
    reset()
    conversationId.adopt(id)
    setOpenedId(id)
    setActiveId(id)
    void fetchTurns(id)
  }, [conversationId, fetchTurns, reset])

  // Resolves when the page has loaded, so the runtime can show its loading state.
  const loadEarlier = useCallback(async () => {
    if (!openedId || loading.current) return
    if (history.status === 'error' && !messages.length) await fetchTurns(openedId)
    else if (history.nextBefore !== undefined) await fetchTurns(openedId, history.nextBefore)
  }, [fetchTurns, history, messages.length, openedId])

  async function request(message: Message) {
    const controller = new AbortController()

    // This ref also blocks duplicate submissions before React publishes pending state.

    active.current = controller
    failed.current = message
    setPartial('')
    setStatus('pending')
    setError(null)
    setCanRetry(false)

    try {

      // The backend accepts one message, not the local transcript. The citizen message's ID is its
      // message ID, so a retry of it is answered once; the chat's ID is created with the first message.

      const snapshot = conversationId.snapshot()
      const id = conversationId.ensure()
      // A lost reply is asked again once and an answer still being made is collected, always with the same message ID; streamed text shows as it arrives
      const reply = await askWithRetries(
        () => service(message.text, controller.signal, id, message.id, text => {
          if (!controller.signal.aborted && active.current === controller) setPartial(text)
        }),
        controller.signal,
        () => active.current === controller,
      )
      if (reply === undefined) return

      // Cancellation/reset may win even when a service resolves after being aborted.

      if (controller.signal.aborted || active.current !== controller) return
      // Injected preview services obey the same empty-response UI rule.
      if (!reply.answer.trim()) throw new ChatError(502, 'No answer was returned. You can try again.', 'empty')
      if (!conversationId.save(snapshot, reply.conversationId)) return
      setMessages(previous => [
        ...previous,
        {
          id: crypto.randomUUID(),
          sender: 'ai',
          text: reply.answer,
          ...(reply.blocks?.length ? { blocks: reply.blocks } : {}),
          createdAt: Date.now(),
        },
      ])
      const saved = conversationId.current()
      if (saved) {
        setActiveId(saved)
        settings.current.onAnswered?.({ conversationId: saved, question: message.text, at: Date.now() })
      }
      failed.current = null
      setPartial('')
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
      setStatus(next.kind === 'empty' ? 'empty' : 'error')
      if (next.status === 401) onSessionRejected?.()
    } finally {
      if (active.current === controller) active.current = null
    }
  }

  function submit(text: string) {
    // Wait until a saved chat has loaded, so the new question lands after its history.
    if (active.current || (openedId && !messages.length && history.status !== 'idle')) return false
    const value = text.trim()
    if (
      !value ||
      Array.from(value).length > MAX_MESSAGE_CHARS ||
      new TextEncoder().encode(JSON.stringify({ message: value, conversation_id: conversationId.current() })).length > 16384
    ) {
      failed.current = null
      setCanRetry(false)
      setStatus('error')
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
    void request(message)
    return true
  }

  // Retrying resends the existing turn with the same message ID, so the backend answers it once.

  function retry() {
    if (!active.current && failed.current) void request(failed.current)
  }

  return { messages, partial, status, error, submit, retry, canRetry, cancel, reset, resets, open, openedId, activeId, history, loadEarlier }
}

function savedMessages(turns: SavedTurn[]): Message[] {
  return turns.flatMap(turn => [
    { id: `saved-${turn.seq}-q`, sender: 'citizen' as const, text: turn.question, createdAt: turn.createdAt },
    {
      id: `saved-${turn.seq}-a`, sender: 'ai' as const, text: turn.answer, createdAt: turn.answeredAt ?? turn.createdAt,
      ...(turn.blocks?.length ? { blocks: turn.blocks } : {}),
    },
  ])
}

export type Conversation = ReturnType<typeof useConversation>
