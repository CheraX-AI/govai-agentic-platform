// Suggested next questions; choosing one sends it in the current chat.
import { useId } from 'react'
import { strings } from '../../../chat/strings'
import type { FollowUpQuestionsBlock as FollowUps } from '../../../chat/types'
import type { BlockActions } from './registry'

export function FollowUpQuestionsBlock({ block, onAsk, busy }: { block: FollowUps } & BlockActions) {
  const heading = useId()
  return (
    <section className="block block-follow-ups" aria-labelledby={heading}>
      <h3 id={heading}>{strings.followUps}</h3>
      <ul>
        {block.items.map((question, index) => (
          <li key={index}>
            <button type="button" disabled={busy || !onAsk} onClick={() => onAsk?.(question)}>{question}</button>
          </li>
        ))}
      </ul>
    </section>
  )
}
