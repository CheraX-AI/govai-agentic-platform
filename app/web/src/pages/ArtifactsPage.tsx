// Artifacts page: the citizen's application drafts and the documents kept in the Wallet.
import { useCallback, useEffect, useRef, useState } from 'react'
import { useAuth } from '../auth/AuthContext'
import { documentLabel, draftStatusLabel, fieldLabel, formatDate, formTitle, statusLabel } from '../documents/labels'
import { DocumentError, getDraft, listDocuments, listDrafts } from '../services/documentApi'
import type { ApplicationDraft, DraftSummary, WalletDocument } from '../services/documentApi'
import '../styles/wallet.css'
import '../styles/artifacts.css'

export type ArtifactsService = {
  listDrafts: typeof listDrafts
  getDraft: typeof getDraft
  listDocuments: typeof listDocuments
}

type Load<T> = { status: 'loading' } | { status: 'ready'; items: T[] } | { status: 'error'; message: string }
type Details = { state: 'loading' } | { state: 'ready'; draft: ApplicationDraft } | { state: 'failed'; message: string }

const defaultService: ArtifactsService = { listDrafts, getDraft, listDocuments }

export default function ArtifactsPage({ service = defaultService }: { service?: ArtifactsService }) {
  const { retry } = useAuth()
  const [drafts, setDrafts] = useState<Load<DraftSummary>>({ status: 'loading' })
  const [documents, setDocuments] = useState<Load<WalletDocument>>({ status: 'loading' })
  const [open, setOpen] = useState<string>()
  const [details, setDetails] = useState<Record<string, Details>>({})
  const [attempt, setAttempt] = useState(0)
  const retryRef = useRef(retry)
  useEffect(() => { retryRef.current = retry }, [retry])

  // A rejected session asks the auth layer to check it again; other errors show their message.
  const failure = useCallback((caught: unknown) => {
    if (caught instanceof DocumentError && caught.status === 401) void retryRef.current({ background: true })
    return caught instanceof DocumentError ? caught.message : 'This list is temporarily unavailable. Please try again.'
  }, [])

  useEffect(() => {
    const controller = new AbortController()
    service.listDrafts(controller.signal)
      .then(items => setDrafts({ status: 'ready', items }))
      .catch(caught => {
        if (controller.signal.aborted) return
        // core serves drafts only with agent access on; until then there are simply no applications
        if (caught instanceof DocumentError && caught.status === 404) setDrafts({ status: 'ready', items: [] })
        else setDrafts({ status: 'error', message: failure(caught) })
      })
    service.listDocuments(controller.signal)
      .then(list => setDocuments({ status: 'ready', items: list.items.filter(item => item.status !== 'discarded') }))
      .catch(caught => { if (!controller.signal.aborted) setDocuments({ status: 'error', message: failure(caught) }) })
    return () => controller.abort()
  }, [service, attempt, failure])

  // Values are loaded only when the citizen opens a draft, and again on each open.
  function toggle(id: string) {
    if (open === id) {
      setOpen(undefined)
      return
    }
    setOpen(id)
    setDetails(current => ({ ...current, [id]: { state: 'loading' } }))
    service.getDraft(id, new AbortController().signal)
      .then(draft => setDetails(current => ({ ...current, [id]: { state: 'ready', draft } })))
      .catch(caught => setDetails(current => ({ ...current, [id]: { state: 'failed', message: failure(caught) } })))
  }

  const refresh = () => {
    setDrafts({ status: 'loading' })
    setDocuments({ status: 'loading' })
    setAttempt(value => value + 1)
  }

  return (
    <section className="wallet-page artifacts-page" aria-labelledby="artifacts-heading">
      <header className="wallet-heading">
        <div>
          <h1 id="artifacts-heading">Artifacts</h1>
          <p>Applications you filled with GovAI are saved here as drafts, with the documents in your Wallet. Nothing is sent to a department from this page.</p>
        </div>
      </header>

      <section className="artifacts-section" aria-labelledby="artifacts-applications" aria-busy={drafts.status === 'loading'}>
        <h2 id="artifacts-applications">Applications</h2>
        {drafts.status === 'loading' && <ul className="wallet-skeleton" aria-label="Loading your applications">{[0, 1].map(index => <li key={index} />)}</ul>}
        {drafts.status === 'error' && (
          <div className="wallet-state">
            <p>{drafts.message}</p>
            <button type="button" onClick={refresh}>Try again</button>
          </div>
        )}
        {drafts.status === 'ready' && !drafts.items.length && (
          <div className="wallet-state">
            <p>No applications yet. Ask GovAI in chat to help you apply for a service; your draft is saved here.</p>
          </div>
        )}
        {drafts.status === 'ready' && drafts.items.length > 0 && (
          <ul className="wallet-list">
            {drafts.items.map(draft => {
              const title = formTitle(draft.formId)
              const shown = details[draft.id]
              return (
                <li key={draft.id} className="wallet-card">
                  <div className="wallet-card-head">
                    <div>
                      <h3>{title}</h3>
                      <p className="wallet-meta">
                        Updated <time dateTime={new Date(draft.updatedAt).toISOString()}>{formatDate(draft.updatedAt)}</time>
                      </p>
                    </div>
                    <span className={`wallet-status artifacts-status-${draft.status}`}>{draftStatusLabel[draft.status]}</span>
                  </div>
                  <button type="button" className="wallet-secondary artifacts-toggle" aria-expanded={open === draft.id}
                    aria-controls={`draft-${draft.id}`} onClick={() => toggle(draft.id)}>
                    {open === draft.id ? `Hide details of ${title}` : `View details of ${title}`}
                  </button>
                  {open === draft.id && (
                    <div id={`draft-${draft.id}`} className="artifacts-details" aria-busy={shown?.state === 'loading'}>
                      {shown?.state === 'loading' && <p className="wallet-meta">Loading your details…</p>}
                      {shown?.state === 'failed' && <p className="wallet-meta">{shown.message}</p>}
                      {shown?.state === 'ready' && <DraftDetails draft={shown.draft} />}
                    </div>
                  )}
                </li>
              )
            })}
          </ul>
        )}
      </section>

      <section className="artifacts-section" aria-labelledby="artifacts-documents" aria-busy={documents.status === 'loading'}>
        <h2 id="artifacts-documents">Documents</h2>
        {documents.status === 'loading' && <ul className="wallet-skeleton" aria-label="Loading your documents">{[0].map(index => <li key={index} />)}</ul>}
        {documents.status === 'error' && (
          <div className="wallet-state">
            <p>{documents.message}</p>
            <button type="button" onClick={refresh}>Try again</button>
          </div>
        )}
        {documents.status === 'ready' && !documents.items.length && (
          <div className="wallet-state">
            <p>No documents yet. <a href="/app/wallet">Add your NIC or birth certificate in the Wallet.</a></p>
          </div>
        )}
        {documents.status === 'ready' && documents.items.length > 0 && (
          <ul className="wallet-list">
            {documents.items.map(item => (
              <li key={item.id} className="wallet-card">
                <div className="wallet-card-head">
                  <div>
                    <h3>{documentLabel[item.documentType]}</h3>
                    <p className="wallet-meta">
                      Added <time dateTime={new Date(item.createdAt).toISOString()}>{formatDate(item.createdAt)}</time>
                    </p>
                  </div>
                  <span className="wallet-status">{statusLabel[item.status]}</span>
                </div>
                <a className="artifacts-link" href="/app/wallet">Open in Wallet</a>
              </li>
            ))}
          </ul>
        )}
      </section>
    </section>
  )
}

function DraftDetails({ draft }: { draft: ApplicationDraft }) {
  const entries = Object.entries(draft.values)
  return (
    <>
      {entries.length > 0 ? (
        <dl className="artifacts-fields">
          {entries.map(([name, value]) => (
            <div key={name}>
              <dt>{fieldLabel(name)}</dt>
              <dd>{value}</dd>
            </div>
          ))}
        </dl>
      ) : <p className="wallet-meta">No details filled in yet.</p>}
      {draft.missing.length > 0 && (
        <p className="wallet-meta">Still needed: {draft.missing.map(fieldLabel).join(', ')}</p>
      )}
      <p className="wallet-meta">
        {draft.status === 'reviewed'
          ? 'You confirmed these details. They have not been submitted to the department yet.'
          : 'To finish or change this application, continue in chat with GovAI.'}
      </p>
    </>
  )
}
