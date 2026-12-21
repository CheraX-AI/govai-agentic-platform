// The latest reply's choices above the message box; picking one sends it as the citizen's reply.
import { useState } from 'react'
import { useAui, useAuiState } from '@assistant-ui/react'
import { latestChoices } from '../../chat/choices'
import { strings } from '../../chat/strings'

export function ChoicePopup() {
  const aui = useAui()
  const running = useAuiState(state => state.thread.isRunning)
  const last = useAuiState(state => state.thread.messages.at(-1))
  const [hidden, setHidden] = useState<string>()
  const choice = latestChoices(last)
  if (running || !last || !choice || hidden === last.id) return null
  return (
    <div className="choice-popup" role="group" aria-label={strings.choices}>
      <div className="choice-popup-head">
        <span>{choice.question}</span>
        <button type="button" className="choice-popup-close" aria-label={strings.hideChoices} title={strings.hideChoices} onClick={() => setHidden(last.id)}>×</button>
      </div>
      <div className="choice-popup-options">
        {choice.options.map(option => (
          <button type="button" key={option.label} onClick={() => aui.thread.append(option.label)}>{option.label}</button>
        ))}
      </div>
    </div>
  )
}
