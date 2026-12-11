// A personal document checklist; ticks stay in this page only and are never sent anywhere.
import { useId, useState } from 'react'
import { strings } from '../../../chat/strings'
import type { DocumentChecklistBlock as Checklist } from '../../../chat/types'

export function DocumentChecklistBlock({ block }: { block: Checklist }) {
  const heading = useId()
  const [ready, setReady] = useState<boolean[]>(() => block.items.map(() => false))
  const count = ready.filter(Boolean).length
  return (
    <section className="block block-checklist" aria-labelledby={heading} aria-describedby={`${heading}-note`}>
      <h3 id={heading}>{block.title ?? strings.checklist}</h3>
      <p id={`${heading}-note`} className="block-muted">{strings.checklistNote}</p>
      <p className="block-progress" role="status">{strings.checklistProgress(count, block.items.length)}</p>
      <ul>
        {block.items.map((item, index) => (
          <li key={index}>
            <label>
              <input
                type="checkbox"
                checked={ready[index]}
                onChange={event => {
                  const checked = event.target.checked
                  setReady(previous => previous.map((value, i) => i === index ? checked : value))
                }}
              />
              <span>
                {item.text}{' '}
                <span className={`block-tag${item.required ? ' required' : ''}`}>{item.required ? strings.required : strings.optional}</span>
                {item.note && <small className="block-muted">{item.note}</small>}
              </span>
            </label>
          </li>
        ))}
      </ul>
    </section>
  )
}
