// A saved application draft as a card; the values are loaded for the logged-in citizen when it shows.
import { useEffect, useId, useState } from 'react'
import { strings } from '../../../chat/strings'
import type { ApplicationDraftBlock as Draft } from '../../../chat/types'
import { getDraft } from '../../../services/documentApi'
import type { ApplicationDraft } from '../../../services/documentApi'

type Load = { state: 'loading' } | { state: 'ready'; draft: ApplicationDraft } | { state: 'failed' }

export function ApplicationDraftBlock({ block }: { block: Draft }) {
  const heading = useId()
  const [load, setLoad] = useState<Load>({ state: 'loading' })
  const [attempt, setAttempt] = useState(0)

  useEffect(() => {
    // Values are never in the chat itself; they come from the citizen's own draft each time
    const controller = new AbortController()
    getDraft(block.draft_id, controller.signal)
      .then(draft => setLoad({ state: 'ready', draft }))
      .catch(() => { if (!controller.signal.aborted) setLoad({ state: 'failed' }) })
    return () => controller.abort()
  }, [block.draft_id, attempt])

  return (
    <section className="block block-draft" aria-labelledby={heading} aria-busy={load.state === 'loading'}>
      <header className="block-draft-head">
        <h3 id={heading}>{block.title}</h3>
        {load.state === 'ready' && <span className={`block-tag draft-${load.draft.status}`}>{strings.draft.status[load.draft.status]}</span>}
      </header>
      {load.state === 'failed' ? (
        <p role="alert">
          {strings.draft.unavailable}{' '}
          <button type="button" className="block-draft-retry" onClick={() => { setLoad({ state: 'loading' }); setAttempt(n => n + 1) }}>{strings.draft.retry}</button>
        </p>
      ) : (
        <dl className="block-draft-fields">
          {block.fields.map(field => (
            <div key={field.name}>
              <dt>{field.label}</dt>
              <dd>{load.state === 'loading' ? strings.draft.loading : load.draft.values[field.name] ?? <span className="block-muted">{strings.draft.empty}</span>}</dd>
            </div>
          ))}
        </dl>
      )}
      <p className="block-muted">{strings.draft.notSubmitted}</p>
    </section>
  )
}
