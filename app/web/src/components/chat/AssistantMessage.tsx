// Citizen and GovAI messages in the thread; GovAI answers show blocks when valid, else the answer text.
import { ActionBarPrimitive, useAui, useAuiState } from '@assistant-ui/react'
import type { ThreadMessage } from '@assistant-ui/react'
import { BLOCKS_PART, partBlocks } from '../../chat/assistant/convert'
import type { ThreadEntry } from '../../chat/assistant/convert'
import { strings } from '../../chat/strings'
import { BlockList } from './blocks/BlockList'
import { SafeMarkdown } from './SafeMarkdown'
import '../../styles/messageTemplates.css'

const textOf = (message: ThreadMessage) => message.content.flatMap(part => part.type === 'text' ? [part.text] : []).join('\n')

function Meta({ message, own }: { message: ThreadMessage; own: boolean }) {
  return (
    <div className="message-meta">
      <strong>{own ? strings.you : strings.govai}</strong>
      <time dateTime={message.createdAt.toISOString()}>
        {message.createdAt.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })}
      </time>
    </div>
  )
}

// Small copy icon under a message; it shows a tick once copied.
function CopyAction({ label, copied, className }: { label: string; copied: boolean; className: string }) {
  return (
    <ActionBarPrimitive.Root className={`message-actions ${className}`}>
      <ActionBarPrimitive.Copy aria-label={label} title={label}>
        <svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
          {copied
            ? <path d="M5 12.5l4.5 4.5L19 7.5" />
            : <><rect x="9" y="9" width="11" height="11" rx="2" /><path d="M5 15V6a2 2 0 0 1 2-2h9" /></>}
        </svg>
      </ActionBarPrimitive.Copy>
      <span role="status" className="sr-only">{copied ? strings.copied : ''}</span>
    </ActionBarPrimitive.Root>
  )
}

export function UserMessage() {
  const message = useAuiState(state => state.message)
  return (
    <article className="chat-message citizen" aria-label={`${strings.you} message`}>
      <Meta message={message} own />
      <div className="message-bubble">{textOf(message)}</div>
      <CopyAction label={strings.copyMessage} copied={message.isCopied} className="citizen-actions" />
    </article>
  )
}

export function AssistantMessage() {
  const message = useAuiState(state => state.message)
  const running = useAuiState(state => state.thread.isRunning)
  const latest = useAuiState(state => state.thread.messages.at(-1)?.id === state.message.id)
  const aui = useAui()
  const text = textOf(message)
  if (message.metadata.isOptimistic) return null
  const progress = message.metadata.custom.progress as ThreadEntry['progress']
  // Streamed text stays plain and clearly marked until the complete answer is validated.
  if (progress) {
    if (!text) return null
    return (
      <section className="chat-partial" aria-label={strings.partialLabel}>
        <p>{progress === 'running' ? strings.partialRunning : progress === 'cancelled' ? strings.partialStopped : strings.partialFailed}</p>
        <div style={{ whiteSpace: 'pre-wrap', overflowWrap: 'anywhere' }}>{text}</div>
      </section>
    )
  }
  const data = message.content.find(part => part.type === 'data' && part.name === BLOCKS_PART)
  const all = data?.type === 'data' ? partBlocks(data.data) : []
  // The latest reply's choices show above the message box; older choices stay visible but can't be picked
  const choice = latest ? all.find(block => block.type === 'clarification') : undefined
  const rest = latest ? all.filter(block => block.type !== 'clarification') : all
  // A reply that is only a choice keeps its question in the thread instead of the plain-text fallback
  const blocks = choice && !rest.length ? [{ type: 'text' as const, text: choice.question }] : rest
  return (
    <article className="chat-message ai" aria-label={`${strings.govai} reply message`}>
      <Meta message={message} own={false} />
      <div className="message-templates">
        <div className="template-bubble">
          {blocks.length
            ? <BlockList blocks={blocks} busy={running} onAsk={latest ? question => aui.thread.append(question) : undefined} />
            : <SafeMarkdown text={text} />}
        </div>
        <CopyAction label={strings.copy} copied={message.isCopied} className="template-controls" />
      </div>
    </article>
  )
}
