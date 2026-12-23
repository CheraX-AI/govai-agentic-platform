// Upload form for a NIC or birth certificate photo, with photo previews and the consent notice.
import { useEffect, useId, useState } from 'react'
import type { DragEvent, FormEvent } from 'react'
import { Button } from '../Button'
import { StatusMessage } from '../StatusMessage'
import { CONSENT_TEXT, documentLabel } from '../../documents/labels'
import { prepareDocumentImage } from '../../documents/image'
import type { DocumentType } from '../../services/documentApi'

const types: DocumentType[] = ['nic', 'birth_certificate']
const ACCEPTED = ['image/jpeg', 'image/png']
const typeHint: Record<DocumentType, string> = {
  nic: 'Front side, and the back if you have it',
  birth_certificate: 'One photo of the certificate',
}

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
    } catch (caught) {
      setProblem(caught instanceof Error ? caught.message : 'The document could not be uploaded.')
    } finally { setPending(false) }
  }

  // Only JPEG and PNG photos are taken; anything else is explained instead of uploaded.
  function pick(file: File | undefined, set: (file: File | undefined) => void) {
    if (file && !ACCEPTED.includes(file.type)) {
      setProblem('Use a JPEG or PNG photo.')
      return
    }
    setProblem('')
    set(file)
  }

  const errorId = `${id}-error`
  const hintId = `${id}-hint`
  const ready = Boolean(selected && front && agreed)
  return (
    <form className="wallet-form upload-form" onSubmit={event => void submit(event)} noValidate>
      <fieldset className="upload-types">
        <legend>Which document?</legend>
        {types.map(type => {
          const taken = openTypes.includes(type)
          return (
            <label key={type} className={`upload-type${selected === type ? ' selected' : ''}${taken ? ' taken' : ''}`}>
              <input type="radio" name={`${id}-type`} value={type} checked={selected === type} disabled={taken}
                onChange={() => setDocumentType(type)} />
              <span className="upload-type-text">
                <strong>{documentLabel[type]}</strong>
                <small>{taken ? 'Already in your Wallet' : typeHint[type]}</small>
              </span>
            </label>
          )
        })}
      </fieldset>

      <div className={`upload-photos${selected === 'nic' ? ' two' : ''}`}>
        <PhotoPicker id={`${id}-front`} label="Front side" required file={front} disabled={pending}
          describedBy={problem ? errorId : undefined} onPick={file => pick(file, setFront)} />
        {selected === 'nic' && (
          <PhotoPicker id={`${id}-back`} label="Back side" file={back} disabled={pending} onPick={file => pick(file, setBack)} />
        )}
      </div>

      <div className="wallet-consent upload-consent">
        <p id={`${id}-consent`}>{CONSENT_TEXT}</p>
        <label className="wallet-choice">
          <input type="checkbox" checked={agreed} aria-describedby={`${id}-consent`} onChange={event => setAgreed(event.target.checked)} />
          <span>I agree</span>
        </label>
      </div>

      {problem && <p id={errorId} className="wallet-error" role="alert">{problem}</p>}
      <div className="upload-submit">
        <Button type="submit" pending={pending} disabled={!agreed || !selected} aria-describedby={ready ? undefined : hintId}>
          {pending ? 'Uploading…' : submitLabel}
        </Button>
        {!ready && !pending && (
          <p id={hintId} className="upload-hint">
            {!front ? 'Add a photo of the front side' : 'Agree to the notice'} to continue.
          </p>
        )}
      </div>
    </form>
  )
}

// One photo slot: click or drop a photo, see a preview, change or remove it.
function PhotoPicker({ id, label, required = false, file, disabled, describedBy, onPick }: {
  id: string
  label: string
  required?: boolean
  file?: File
  disabled: boolean
  describedBy?: string
  onPick: (file: File | undefined) => void
}) {
  const [preview, setPreview] = useState<{ file: File; url: string }>()
  const [dragging, setDragging] = useState(false)

  // The preview is read from the chosen photo itself; a stale read is ignored.
  useEffect(() => {
    if (!file) return
    let current = true
    const reader = new FileReader()
    reader.onload = () => { if (current && typeof reader.result === 'string') setPreview({ file, url: reader.result }) }
    reader.readAsDataURL(file)
    return () => { current = false; reader.abort() }
  }, [file])

  function drop(event: DragEvent<HTMLLabelElement>) {
    event.preventDefault()
    setDragging(false)
    if (!disabled) onPick(event.dataTransfer.files?.[0])
  }

  return (
    <div className="upload-photo">
      <span className="upload-photo-label">
        {label} <small>{required ? '(required)' : '(optional)'}</small>
      </span>
      <input id={id} className="upload-input" type="file" accept={ACCEPTED.join(',')} disabled={disabled}
        aria-label={`${label} photo${required ? '' : ' (optional)'}`} aria-describedby={describedBy}
        onChange={event => { onPick(event.target.files?.[0]); event.target.value = '' }} />
      {file ? (
        <div className="upload-chosen">
          {preview?.file === file ? <img src={preview.url} alt={`${label} preview`} /> : <span className="upload-thumb" aria-hidden="true" />}
          <div className="upload-chosen-text">
            <span className="upload-file-name">{file.name}</span>
            <small>{formatSize(file.size)}</small>
            <div className="upload-chosen-actions">
              <label htmlFor={id} className="wallet-secondary upload-change">Change</label>
              <button type="button" className="wallet-secondary" disabled={disabled} aria-label={`Remove ${label.toLowerCase()} photo`}
                onClick={() => onPick(undefined)}>Remove</button>
            </div>
          </div>
        </div>
      ) : (
        <label htmlFor={id} className={`upload-drop${dragging ? ' dragging' : ''}`}
          onDragOver={event => { event.preventDefault(); setDragging(true) }}
          onDragLeave={() => setDragging(false)} onDrop={drop}>
          <span className="upload-drop-icon" aria-hidden="true">+</span>
          <span className="upload-drop-title">Choose a photo or drop it here</span>
          <small>JPEG or PNG, up to 5 MB</small>
        </label>
      )}
    </div>
  )
}

function formatSize(bytes: number) {
  if (bytes < 1024 * 1024) return `${Math.max(1, Math.round(bytes / 1024))} KB`
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`
}
