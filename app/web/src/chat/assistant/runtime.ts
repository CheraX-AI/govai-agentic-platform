// Connects the conversation state to an Assistant UI external-store runtime.
import { useEffect, useMemo, useRef } from 'react'
import { useExternalStoreRuntime } from '@assistant-ui/react'
import type { AppendMessage, AssistantRuntime } from '@assistant-ui/react'
import type { Conversation } from '../useConversation'
import { convertMessage } from './convert'
import type { ThreadEntry } from './convert'

// The conversation stays the single owner of chat state; the runtime only reads it and forwards actions.
export function useGovRuntime(conversation: Conversation): AssistantRuntime {
  const { messages, partial, status, history, openedId, resets } = conversation
  const entries = useMemo(() => withProgress(messages, partial, status), [messages, partial, status])
  const latest = useRef(conversation)
  useEffect(() => { latest.current = conversation })
  const self = useRef<AssistantRuntime | null>(null)

  const runtime = useExternalStoreRuntime<ThreadEntry>({
    messages: entries,
    convertMessage,
    isRunning: status === 'pending',
    hasEarlier: Boolean(openedId) && history.nextBefore !== undefined,
    onLoadEarlier: () => latest.current.loadEarlier(),
    onNew: async (message: AppendMessage) => {
      const text = message.content.flatMap(part => part.type === 'text' ? [part.text] : []).join('\n')
      // A refused question (too long, or a reply still loading) goes back into the input box.
      if (!latest.current.submit(text) && message.role === 'user') self.current?.thread.composer.setText(text)
    },
    onCancel: async () => latest.current.cancel(),
  })
  useEffect(() => { self.current = runtime }, [runtime])

  // New chat, logout and opening a saved chat also clear the input box.
  const cleared = useRef(resets)
  useEffect(() => {
    if (cleared.current === resets) return
    cleared.current = resets
    runtime.thread.composer.setText('')
  }, [resets, runtime])

  return runtime
}

// Adds the in-progress reply while waiting, and keeps its partial text after a stop or failure.
export function withProgress(messages: ThreadEntry[], partial: string, status: Conversation['status']): ThreadEntry[] {
  if (status !== 'pending' && !partial) return messages
  const question = messages.findLast(message => message.sender === 'citizen')
  const progress = status === 'pending' ? 'running' : status === 'cancelled' ? 'cancelled' : 'error'
  return [...messages, {
    id: `progress-${question?.id ?? 'none'}`,
    sender: 'ai',
    text: partial,
    createdAt: question?.createdAt ?? 0,
    progress,
  }]
}
