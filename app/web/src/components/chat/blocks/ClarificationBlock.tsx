// A question back to the citizen; choosing an option sends it as their next message.
import { useId } from 'react'
import { strings } from '../../../chat/strings'
import type { ClarificationBlock as Clarification } from '../../../chat/types'
import type { BlockActions } from './registry'

export function ClarificationBlock({ block, onAsk, busy }: { block: Clarification } & BlockActions) {
  const heading = useId()
  return (
    <section className="block block-clarification" aria-labelledby={heading}>
      <h3 id={heading}>{block.question}</h3>
      <p className="block-muted">{strings.clarification}</p>
      <div className="block-options">
        {block.options.map((option, index) => (
          <button type="button" key={index} disabled={busy || !onAsk} onClick={() => onAsk?.(option.label)}>{option.label}</button>
        ))}
      </div>
    </section>
  )
}
