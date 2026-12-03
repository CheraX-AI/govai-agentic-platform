import { ChatError } from '../services/chatApi.ts'
import type { ChatService } from '../chat/types.ts'

// Explicit development preview only. Never a fallback from a failed real request.

export function createChatPreviewService(outcome: 'success' | 'error' | 'empty' | 'stream' | 'interrupted' = 'success'): ChatService {
  return (_message, signal, _conversationId, _messageId, onText) => new Promise((resolve, reject) => {
    signal.throwIfAborted()
    const abort = () => {
      clearTimeout(timer)
      clearInterval(progress)
      reject(new DOMException('Preview cancelled', 'AbortError'))
    }

    // A short delay lets the same UI exercise pending and cancellation without I/O.

    const streaming = outcome === 'stream' || outcome === 'interrupted'
    const answer = 'Synthetic progressive reply. English example €. This text is incomplete until the final response arrives. Source [2] is available only after completion.'
    let length = 0
    const progress = setInterval(() => {
      if (!streaming || signal.aborted) return
      length = Math.min(answer.length, length + 28)
      onText?.(answer.slice(0, length))
    }, 180)
    const timer = setTimeout(() => {
      clearInterval(progress)
      signal.removeEventListener('abort', abort)
      if (outcome === 'interrupted') {
        reject(new ChatError(502, 'Synthetic stream interrupted. Any partial text is incomplete. No backend request was made.'))
      } else if (outcome === 'error') {
        reject(new ChatError(503, 'Synthetic preview error. No backend request was made.'))
      } else if (outcome === 'empty') {
        reject(new ChatError(502, 'No answer was returned. You can try again.', 'empty'))
      } else {
        resolve({
          answer: streaming ? answer : 'Synthetic preview reply **with a known page [2]**. A second source has no page [1]. This reference is missing [99]. These are citation examples, not AI-generated government guidance. No backend request was made.',
          sources: [
            { number: 2, title: 'Synthetic document - preview only', page: 3 },
            { number: 1, title: 'Synthetic document without a page - preview only' },
          ],
        })
      }
    }, streaming ? 1800 : 600)
    signal.addEventListener('abort', abort, { once: true })
  })
}
