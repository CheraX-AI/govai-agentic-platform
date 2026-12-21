// Upload form for a NIC or birth certificate photo, with the consent notice.
import { useId, useRef, useState } from 'react'
import type { FormEvent } from 'react'
import { Button } from '../Button'
import { StatusMessage } from '../StatusMessage'
import { CONSENT_TEXT, documentLabel } from '../../documents/labels'
import { prepareDocumentImage } from '../../documents/image'
import type { DocumentType } from '../../services/documentApi'

const types: DocumentType[] = ['nic', 'birth_certificate']

export function DocumentUploadForm({ consentVersion, openTypes, submitLabel, onSubmit, initialType }: {
  consentVersion?: string
  openTypes: DocumentType[]
  submitLabel: string
  onSubmit: (input: { documentType: DocumentType; front: Blob; back?: Blob }) => Promise<void>
  initialType?: DocumentType
}) {
  const id = useId()
  const firstFree = types.find(type => !openTypes.includes(type))
  const [documentType, setDocumentType] = useState<DocumentType | undefined>(initialType ?? firstFree)
  const [front, setFront] = useState<File>()
  const [back, setBack] = useState<File>()
  const [agreed, setAgreed] = useState(false)
  const [pending, setPending] = useState(false)
  const [problem, setProblem] = useState('')
  const frontInput = useRef<HTMLInputElement>(null)
  const backInput = useRef<HTMLInputElement>(null)
  const selected = documentType && !openTypes.includes(documentType) ? documentType : firstFree

  if (!consentVersion) return <StatusMessage kind="error">Document upload is not available yet.</StatusMessage>

  async function submit(event: FormEvent) {
    event.preventDefault()
    if (!selected) { setProblem('Both documents are already in your Wallet.'); return }
    if (!front) { setProblem('Choose a photo of the front side.'); return }
    setProblem('')
    setPending(true)
    try {
      const preparedFront = await prepareDocumentImage(front)
      const preparedBack = selected === 'nic' && back ? await prepareDocumentImage(back) : undefined
      await onSubmit({ documentType: selected, front: preparedFront, ...(preparedBack ? { back: preparedBack } : {}) })
      setFront(undefined)
      setBack(undefined)
      setAgreed(false)
      if (frontInput.current) frontInput.current.value = ''
      if (backInput.current) backInput.current.value = ''
    } catch (caught) {
      setProblem(caught instanceof Error ? caught.message : 'The document could not be uploaded.')
    } finally { setPending(false) }
  }

  const errorId = `${id}-error`
  return (
    <form className="wallet-form" onSubmit={event => void submit(event)} noValidate>
      <fieldset>
        <legend>Document</legend>
        {types.map(type => {
          const taken = openTypes.includes(type)
          return (
            <label key={type} className="wallet-choice">
              <input type="radio" name={`${id}-type`} value={type} checked={selected === type} disabled={taken}
                onChange={() => setDocumentType(type)} />
              <span>{documentLabel[type]}{taken && <small> — Already in your Wallet</small>}</span>
            </label>
          )
        })}
      </fieldset>
      <label className="wallet-file" htmlFor={`${id}-front`}>Front side (required)</label>
      <input id={`${id}-front`} ref={frontInput} type="file" accept="image/jpeg,image/png"
        aria-describedby={problem ? errorId : undefined} onChange={event => setFront(event.target.files?.[0])} />
      {selected === 'nic' && (
        <>
          <label className="wallet-file" htmlFor={`${id}-back`}>Back side (optional)</label>
          <input id={`${id}-back`} ref={backInput} type="file" accept="image/jpeg,image/png"
            onChange={event => setBack(event.target.files?.[0])} />
        </>
      )}
      <div className="wallet-consent">
        <p id={`${id}-consent`}>{CONSENT_TEXT}</p>
        <label className="wallet-choice">
          <input type="checkbox" checked={agreed} aria-describedby={`${id}-consent`} onChange={event => setAgreed(event.target.checked)} />
          <span>I agree</span>
        </label>
      </div>
      {problem && <p id={errorId} className="wallet-error" role="alert">{problem}</p>}
      <Button type="submit" pending={pending} disabled={!agreed || !selected}>{submitLabel}</Button>
    </form>
  )
}
