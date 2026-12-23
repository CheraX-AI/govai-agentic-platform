// Review the details read from a document and confirm the ones to save.
import { useCallback, useEffect, useRef, useState } from 'react'
import { Button } from '../Button'
import { StatusMessage } from '../StatusMessage'
import { documentShort, fieldLabel, statusLabel } from '../../documents/labels'
import { confirmDocument, discardDocument, DocumentError, getDocument } from '../../services/documentApi'
import type { ConfirmResult, Decision, DocumentReview as Review, ReviewField } from '../../services/documentApi'

export type ReviewService = {
  get: (id: string, signal: AbortSignal) => Promise<Review>
  confirm: (id: string, revision: number, decisions: Record<string, Decision>, signal: AbortSignal) => Promise<ConfirmResult>
  discard: (id: string, signal: AbortSignal) => Promise<void>
}

const gateway: ReviewService = { get: getDocument, confirm: confirmDocument, discard: discardDocument }

type Choice = { mode: Decision['action']; value: string }

function defaults(fields: ReviewField[]) {
  const choices: Record<string, Choice> = {}
  for (const field of fields) {
    if (!field.savedToProfile) continue
    choices[field.name] = { mode: field.candidate.value !== null && !field.conflict ? 'accept' : 'keep', value: field.candidate.value ?? '' }
  }
  return choices
}

export function DocumentReview({ id, onConfirmed, onDiscarded, onBack, onSessionRejected, service = gateway }: {
  id: string
  onConfirmed: (result: ConfirmResult) => void
  onDiscarded: () => void
  onBack: () => void
  onSessionRejected?: () => void
  service?: ReviewService
}) {
  const [review, setReview] = useState<Review>()
  const [error, setError] = useState('')
  const [choices, setChoices] = useState<Record<string, Choice>>({})
  const [invalid, setInvalid] = useState<string[]>([])
  const [saving, setSaving] = useState(false)
  const [asking, setAsking] = useState(false)
  const heading = useRef<HTMLHeadingElement>(null)
  const source = useRef(service)
  const rejected = useRef(onSessionRejected)
  useEffect(() => { source.current = service }, [service])
  useEffect(() => { rejected.current = onSessionRejected }, [onSessionRejected])
  const refused = useCallback((caught: unknown) => {
    if (caught instanceof DocumentError && caught.status === 401) rejected.current?.()
  }, [])

  const load = useCallback(async (signal: AbortSignal) => {
    try {
      const loaded = await source.current.get(id, signal)
      if (signal.aborted) return
      setReview(loaded)
      setChoices(defaults(loaded.fields))
      setInvalid([])
      setError('')
    } catch (caught) {
      if (!signal.aborted) { refused(caught); setError(caught instanceof Error ? caught.message : 'The document could not be loaded.') }
    }
  }, [id, refused])

  useEffect(() => {
    const controller = new AbortController()
    void load(controller.signal)
    return () => controller.abort()
  }, [load])

  const ready = review !== undefined
  useEffect(() => { if (ready) heading.current?.focus() }, [ready])

  const setChoice = (name: string, change: Partial<Choice>) =>
    setChoices(previous => ({ ...previous, [name]: { ...previous[name], ...change } }))

  async function confirm() {
    if (!review) return
    const decisions: Record<string, Decision> = {}
    for (const [name, choice] of Object.entries(choices)) {
      decisions[name] = choice.mode === 'edit' ? { action: 'edit', value: choice.value.trim() } : { action: choice.mode }
    }
    setSaving(true)
    setError('')
    try {
      onConfirmed(await source.current.confirm(id, review.profileRevision, decisions, new AbortController().signal))
    } catch (caught) {
      refused(caught)
      if (caught instanceof DocumentError && caught.code === 'profile_changed') {
        await load(new AbortController().signal)
        setError(caught.message)
      } else {
        if (caught instanceof DocumentError && caught.code === 'field_invalid') setInvalid(caught.fields)
        setError(caught instanceof Error ? caught.message : 'The details could not be saved.')
      }
    } finally { setSaving(false) }
  }

  async function discard() {
    setSaving(true)
    try {
      await source.current.discard(id, new AbortController().signal)
      onDiscarded()
    } catch (caught) {
      refused(caught)
      setError(caught instanceof Error ? caught.message : 'The document could not be discarded.')
      setAsking(false)
    } finally { setSaving(false) }
  }

  if (!review) {
    return (
      <div className="wallet-review">
        {error ? <StatusMessage kind="error">{error}</StatusMessage> : <p role="status">Loading details…</p>}
        <button type="button" className="wallet-secondary" onClick={onBack}>Back</button>
      </div>
    )
  }

  const name = documentShort[review.documentType]
  if (review.status !== 'completed') {
    return (
      <div className="wallet-review">
        <h2 ref={heading} tabIndex={-1}>{name}</h2>
        <p role="status">{statusLabel[review.status]}. There are no details to review yet.</p>
        <button type="button" className="wallet-secondary" onClick={onBack}>Back</button>
      </div>
    )
  }

  const saved = review.fields.filter(field => field.savedToProfile)
  const only = review.fields.filter(field => !field.savedToProfile)
  return (
    <div className="wallet-review">
      <h2 ref={heading} tabIndex={-1}>Review your {name} details</h2>
      {review.issues.length > 0 && <StatusMessage kind="pending">Some parts were hard to read. Check each detail carefully.</StatusMessage>}
      {error && <StatusMessage kind="error">{error}</StatusMessage>}
      {saved.map(field => {
        const choice = choices[field.name] ?? { mode: 'keep', value: '' }
        const bad = invalid.includes(field.name)
        const group = `${id}-${field.name}`
        return (
          <fieldset key={field.name} className="wallet-field">
            <legend>{fieldLabel(field.name)}</legend>
            <p>Read from document: <strong>{field.candidate.value ?? 'Not found'}</strong>
              {field.candidate.confidence === 'low' && <span className="wallet-tag"> Check carefully</span>}</p>
            {field.current && <p>In your profile: {field.current.value}</p>}
            {field.conflict && <p className="wallet-tag">Different from your profile</p>}
            {([['accept', 'Use this'], ['edit', 'Edit'], ['keep', 'Don\'t save']] as const).map(([mode, label]) => (
              <label key={mode} className="wallet-choice">
                <input type="radio" name={group} checked={choice.mode === mode}
                  disabled={mode === 'accept' && field.candidate.value === null} onChange={() => setChoice(field.name, { mode })} />
                <span>{label}</span>
              </label>
            ))}
            {choice.mode === 'edit' && (
              <>
                <label className="sr-only" htmlFor={`${group}-edit`}>{fieldLabel(field.name)}</label>
                {field.name === 'gender' ? (
                  <select id={`${group}-edit`} value={choice.value} aria-invalid={bad || undefined}
                    onChange={event => setChoice(field.name, { value: event.target.value })}>
                    <option value="">Choose</option>
                    <option value="male">Male</option>
                    <option value="female">Female</option>
                  </select>
                ) : (
                  <input id={`${group}-edit`} type={field.name === 'date_of_birth' ? 'date' : 'text'} maxLength={300} value={choice.value}
                    aria-invalid={bad || undefined} onChange={event => setChoice(field.name, { value: event.target.value })} />
                )}
              </>
            )}
            {bad && <p className="wallet-error" role="alert">Check this value.</p>}
          </fieldset>
        )
      })}
      {only.length > 0 && (
        <section aria-labelledby={`${id}-only`}>
          <h3 id={`${id}-only`}>For checking only (not saved)</h3>
          <dl className="wallet-only">
            {only.map(field => (
              <div key={field.name}><dt>{fieldLabel(field.name)}</dt><dd>{field.candidate.value ?? 'Not found'}</dd></div>
            ))}
          </dl>
        </section>
      )}
      <div className="wallet-actions">
        <Button pending={saving} onClick={() => void confirm()}>Confirm and save</Button>
        {asking ? (
          <span className="wallet-confirm">
            <span>Discard this document?</span>
            <button type="button" className="danger" disabled={saving} onClick={() => void discard()}>Discard</button>
            <button type="button" disabled={saving} onClick={() => setAsking(false)}>Cancel</button>
          </span>
        ) : (
          <button type="button" className="wallet-secondary" disabled={saving} onClick={() => setAsking(true)}>Discard document</button>
        )}
        <button type="button" className="wallet-secondary" disabled={saving} onClick={onBack}>Back</button>
      </div>
    </div>
  )
}
