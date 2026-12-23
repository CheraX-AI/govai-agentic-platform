// Chat attachment: upload a document, follow its reading, review it and resume the chat.
import { useEffect, useId, useRef, useState } from 'react'
import type { ReactNode } from 'react'
import { DocumentReview } from '../wallet/DocumentReview'
import type { ReviewService } from '../wallet/DocumentReview'
import { DocumentUploadForm } from '../wallet/DocumentUploadForm'
import { documentShort, failureMessage, UPLOAD_DONE_MESSAGE } from '../../documents/labels'
import { DocumentError, executeDocument, getDocument, listDocuments, uploadDocument } from '../../services/documentApi'
import type { DocumentReview as Review, DocumentType, UploadInput, WalletDocument, WalletList } from '../../services/documentApi'
import type { Conversation } from '../../chat/useConversation'

export type ChatDocumentService = {
  list: (signal: AbortSignal) => Promise<WalletList>
  get: (id: string, signal: AbortSignal) => Promise<Review>
  execute: (id: string, signal: AbortSignal) => Promise<void>
  upload: (input: UploadInput, signal: AbortSignal) => Promise<{ id: string }>
}

const gateway: ChatDocumentService = { list: listDocuments, get: getDocument, execute: executeDocument, upload: uploadDocument }

type Phase = 'reading' | 'ready' | 'failed' | 'slow' | 'saved' | 'stored' | 'resume'
type Tracked = { id: string; type: DocumentType; phase: Phase; failure?: string; message?: string }

const POLL_MS = 6000
const POLL_LIMIT_MS = 5 * 60 * 1000
const OPEN = ['stored', 'pending', 'processing', 'completed']

function Modal({ open, onClose, titleId, label, children }: {
  open: boolean; onClose: () => void; titleId?: string; label?: string; children: ReactNode
}) {
  const dialog = useRef<HTMLDialogElement>(null)
  useEffect(() => {
    const element = dialog.current
    if (!element) return
    if (open && !element.open) {
      if (typeof element.showModal === 'function') element.showModal()
      else element.setAttribute('open', '')
    }
    if (!open && element.open) {
      if (typeof element.close === 'function') element.close()
      else element.removeAttribute('open')
    }
  }, [open])
  return (
    <dialog ref={dialog} className="document-dialog" aria-labelledby={titleId} aria-label={label}
      onCancel={event => { event.preventDefault(); onClose() }} onClose={onClose}>
      {open && children}
    </dialog>
  )
}

export function ChatDocumentUpload({ conversation, open, onClose, service = gateway, review, onSessionRejected }: {
  conversation: Conversation
  open: boolean
  onClose: () => void
  service?: ChatDocumentService
  review?: ReviewService
  onSessionRejected?: () => void
}) {
  const titleId = useId()
  const [listed, setListed] = useState<WalletList>()
  const [problem, setProblem] = useState('')
  const [tracked, setTracked] = useState<Tracked>()
  const [reviewing, setReviewing] = useState(false)
  const [dismissed, setDismissed] = useState(false)
  const source = useRef(service)
  const submit = useRef(conversation.submit)
  useEffect(() => { source.current = service }, [service])
  useEffect(() => { submit.current = conversation.submit }, [conversation.submit])
  const sessionRejected = useRef(onSessionRejected)
  useEffect(() => { sessionRejected.current = onSessionRejected }, [onSessionRejected])

  // A 401 asks the app to check the session again
  function rejected(caught: unknown) {
    const ended = caught instanceof DocumentError && caught.status === 401
    if (ended) sessionRejected.current?.()
    return ended
  }
  const close = () => { setListed(undefined); setProblem(''); onClose() }

  useEffect(() => {
    if (!open) return
    const controller = new AbortController()
    source.current.list(controller.signal)
      .then(page => { if (!controller.signal.aborted) setListed(page) })
      .catch((caught: unknown) => { if (!controller.signal.aborted) { rejected(caught); setProblem(caught instanceof Error ? caught.message : 'The Wallet is not available yet.') } })
    return () => controller.abort()
  }, [open])

  const phase = tracked?.phase
  const trackedId = tracked?.id
  // Follow the reading on a visible tab; give up after five minutes
  useEffect(() => {
    if (!trackedId || phase !== 'reading') return
    const started = Date.now()
    const timer = setInterval(() => {
      if (document.visibilityState !== 'visible') return
      if (Date.now() - started > POLL_LIMIT_MS) { setTracked(value => value && { ...value, phase: 'slow' }); return }
      source.current.get(trackedId, new AbortController().signal).then(review => {
        if (review.status === 'completed') setTracked(value => value && { ...value, phase: 'ready' })
        else if (review.status === 'failed') setTracked(value => value && { ...value, phase: 'failed', failure: review.failureCode })
        else if (review.status === 'confirmed' || review.status === 'discarded') setTracked(undefined)
      }, (caught: unknown) => {
        if (rejected(caught)) setTracked(value => value && { ...value, phase: 'failed', message: 'Your session ended. Please log in again.' })
        else if (caught instanceof DocumentError && caught.status === 404) setTracked(undefined)
      })
    }, POLL_MS)
    return () => clearInterval(timer)
  }, [trackedId, phase])

  const follow = (id: string, type: DocumentType, next: Phase = 'reading') => { setDismissed(false); setTracked({ id, type, phase: next }) }

  async function executeStored(item: WalletDocument) {
    try {
      await source.current.execute(item.id, new AbortController().signal)
      follow(item.id, item.documentType)
      close()
    } catch (caught) { rejected(caught); setProblem(caught instanceof Error ? caught.message : 'The document could not be read.') }
  }

  function confirmed() {
    const type = tracked?.type
    setReviewing(false)
    if (!tracked || !type) return
    // The chat resumes only when it already has messages
    if (conversation.messages.length > 0) {
      setTracked({ ...tracked, phase: submit.current(UPLOAD_DONE_MESSAGE) ? 'saved' : 'resume' })
    } else setTracked({ ...tracked, phase: 'stored' })
  }

  function resume() {
    if (submit.current(UPLOAD_DONE_MESSAGE)) setTracked(value => value && { ...value, phase: 'saved' })
  }

  const openItems = (listed?.items ?? []).filter(item => OPEN.includes(item.status))
  const openTypes = openItems.map(item => item.documentType)
  const name = tracked ? documentShort[tracked.type] : ''

  return (
    <>
      <Modal open={open} onClose={close} titleId={titleId}>
        <button type="button" className="wallet-secondary document-dialog-close" onClick={close}>Close</button>
        <h2 id={titleId}>Attach a document</h2>
        <p role="status">{!listed && !problem ? 'Loading…' : ''}</p>
        {problem && <p className="wallet-error" role="alert">{problem}</p>}
        {listed && openItems.map(item => (
          <div key={item.id} className="wallet-actions">
            <span>{documentShort[item.documentType]}</span>
            {item.status === 'stored' && <button type="button" className="wallet-primary" onClick={() => void executeStored(item)}>Use the copy in your Wallet</button>}
            {(item.status === 'pending' || item.status === 'processing') && (
              <button type="button" className="wallet-secondary" onClick={() => { follow(item.id, item.documentType); close() }}>Already being read</button>
            )}
            {item.status === 'completed' && (
              <button type="button" className="wallet-primary" onClick={() => { follow(item.id, item.documentType, 'ready'); close(); setReviewing(true) }}>Review details</button>
            )}
          </div>
        ))}
        {listed && openTypes.length < 2 && (
          <DocumentUploadForm consentVersion={listed.consentVersion} openTypes={openTypes} submitLabel="Upload and read"
            onSubmit={async input => {
              const result = await source.current.upload({ ...input, consentVersion: listed.consentVersion ?? '', execute: true }, new AbortController().signal)
              follow(result.id, input.documentType)
              close()
            }} />
        )}
      </Modal>
      <Modal open={reviewing} onClose={() => setReviewing(false)} label="Review document details">
        {tracked && (
          <DocumentReview id={tracked.id} service={review} onSessionRejected={() => { rejected(new DocumentError(401, 'session_rejected')) }} onBack={() => setReviewing(false)} onConfirmed={confirmed}
            onDiscarded={() => { setReviewing(false); setTracked(undefined) }} />
        )}
      </Modal>
      {tracked && !dismissed && (
        <div className="chat-document-card">
          <span role="status">
            {tracked.phase === 'reading' && `${name}: Reading…`}
            {tracked.phase === 'ready' && `${name}: Ready for review`}
            {tracked.phase === 'failed' && (tracked.message ?? failureMessage(tracked.failure))}
            {tracked.phase === 'slow' && <>Still reading. Check your <a href="/app/wallet">Wallet</a> later.</>}
            {tracked.phase === 'saved' && 'Details saved. Continuing your application…'}
            {tracked.phase === 'stored' && 'Details saved to your profile.'}
            {tracked.phase === 'resume' && 'Details saved.'}
          </span>
          <div>
            {tracked.phase === 'resume' && <button type="button" className="wallet-primary" onClick={resume}>Continue</button>}
            {tracked.phase === 'ready' && <button type="button" className="wallet-primary" onClick={() => setReviewing(true)}>Review details</button>}
            {tracked.phase === 'failed' && <button type="button" className="wallet-secondary" onClick={() => setTracked(undefined)}>Close</button>}
            <button type="button" className="wallet-secondary" aria-label="Dismiss document status" onClick={() => setDismissed(true)}>Dismiss</button>
          </div>
        </div>
      )}
    </>
  )
}
