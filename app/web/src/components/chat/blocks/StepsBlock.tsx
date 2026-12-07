// Numbered steps for completing a service.
import { useId } from 'react'
import { strings } from '../../../chat/strings'
import type { StepsBlock as Steps } from '../../../chat/types'

export function StepsBlock({ block }: { block: Steps }) {
  const heading = useId()
  return (
    <section className="block block-steps" aria-labelledby={heading}>
      <h3 id={heading}>{block.title ?? strings.steps}</h3>
      <ol>
        {block.items.map((step, index) => (
          <li key={index}>
            {step.title && <strong className="block-step-title">{step.title}</strong>}
            <p>{step.text}</p>
          </li>
        ))}
      </ol>
    </section>
  )
}
