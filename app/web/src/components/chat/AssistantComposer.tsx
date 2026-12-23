// The question box shared by Home and Chat; sends through the runtime and becomes Stop while a reply loads.
import { useRef, useState } from 'react'
import { ComposerPrimitive, useAuiState } from '@assistant-ui/react'
import { strings } from '../../chat/strings'
import type { Conversation } from '../../chat/useConversation'

export function AssistantComposer({ conversation, onAttach }: { conversation: Conversation; onAttach?: () => void }) {
  const composing = useRef(false)
  const running = useAuiState(state => state.thread.isRunning)
  const text = useAuiState(state => state.composer.text)

  // Wrapped text expands the box (buttons drop below) until the field is cleared.
  const [tall, setTall] = useState(false)
  const [measured, setMeasured] = useState(text)
  if (measured !== text) {
    setMeasured(text)
    if (!text) setTall(false)
  }
  const expanded = tall && text !== ''

  return (
    <ComposerPrimitive.Root className={`chat-composer${expanded ? ' expanded' : ''}`} aria-busy={running}>
      <span className="chat-lead" aria-hidden="true">
        <svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">
          <path d="M21 11.5a8.4 8.4 0 0 1-9 8.4 9 9 0 0 1-4-.9L3 20l1.1-4A8.4 8.4 0 0 1 3 11.5 8.6 8.6 0 0 1 12 3a8.6 8.6 0 0 1 9 8.5Z" />
        </svg>
      </span>
      <label className="sr-only" htmlFor="chat-message">{strings.yourMessage}</label>
      <ComposerPrimitive.Input
        id="chat-message"
        rows={1}
        maxRows={7}
        submitMode="none"
        cancelOnEscape={false}
        placeholder={strings.placeholder}
        aria-describedby="chat-input-help"
        aria-invalid={conversation.error?.status === 400 || undefined}
        onHeightChange={height => setTall(previous => previous || height > 41)}
        onCompositionStart={() => { composing.current = true }}
        onCompositionEnd={() => { composing.current = false }}
        onKeyDown={event => {
          // Enter that confirms a Sinhala or Tamil IME composition must not send; 229 covers browsers that report it so.
          if (
            event.key === 'Enter' && !event.shiftKey && !composing.current &&
            !event.nativeEvent.isComposing && event.keyCode !== 229
          ) {
            event.preventDefault()
            if (!running) event.currentTarget.form?.requestSubmit()
          }
        }}
      />
      {onAttach && (
        <>
          <span className="chat-divider" aria-hidden="true" />
          <button type="button" className="chat-attach" aria-label={strings.attach} title={strings.attachTitle} onClick={onAttach}>
            <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
              <path d="m21.4 11.1-9.2 9.2a6 6 0 0 1-8.5-8.5l9.2-9.2a4 4 0 0 1 5.7 5.7l-9.2 9.2a2 2 0 0 1-2.8-2.8l8.5-8.5" />
            </svg>
          </button>
        </>
      )}
      <span className="chat-divider" aria-hidden="true" />
      <button type="button" className="chat-mic" disabled aria-label={strings.micUnavailable} title={strings.micTitle}>
        <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
          <rect x="9" y="3" width="6" height="11" rx="3" />
          <path d="M5.5 11a6.5 6.5 0 0 0 13 0M12 17.5V21" />
        </svg>
      </button>
      <span className="chat-divider" aria-hidden="true" />
      {running ? (
        <ComposerPrimitive.Cancel key="stop" type="button" className="chat-send" aria-label={strings.stop}>
          <svg aria-hidden="true" width="14" height="14" viewBox="0 0 14 14"><rect width="14" height="14" rx="3" fill="currentColor" /></svg>
        </ComposerPrimitive.Cancel>
      ) : (
        <ComposerPrimitive.Send key="send" type="submit" className="chat-send" aria-label={strings.send}>
          {/* Nudged down-left: the plane's visual weight sits top-right of its box. */}
          <svg aria-hidden="true" width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" style={{ transform: 'translate(-1px, 1px)' }}>
            <path d="m22 2-7 20-4-9-9-4z" />
            <path d="M22 2 11 13" />
          </svg>
        </ComposerPrimitive.Send>
      )}
      <span id="chat-input-help" className="sr-only">{strings.inputHelp}</span>
    </ComposerPrimitive.Root>
  )
}
