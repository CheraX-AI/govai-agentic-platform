// One Wallet document with its status and actions.
import { useState } from 'react'
import { DocumentPreview } from './DocumentPreview'
import { documentLabel, documentShort, failureMessage, formatDate, statusLabel } from '../../documents/labels'
import { isReading } from '../../documents/useWallet'
import type { WalletDocument } from '../../services/documentApi'

export function DocumentCard({ document, busy, onExecute, onReview, onDiscard, reviewRef }: {
  document: WalletDocument
  busy: boolean
  onExecute: () => void
  onReview: () => void
  onDiscard: () => void
  reviewRef?: (element: HTMLButtonElement | null) => void
}) {
  const [viewing, setViewing] = useState(false)
  const [asking, setAsking] = useState(false)
  const name = documentShort[document.documentType]
  const { status } = document
  const hasPhotos = status === 'stored' || status === 'pending' || status === 'processing' || status === 'completed'
  const canDiscard = status === 'stored' || status === 'pending' || status === 'completed' || status === 'failed'

  return (
    <li className="wallet-card">
      <div className="wallet-card-head">
        <div>
          <h2>{documentLabel[document.documentType]}</h2>
          <p className="wallet-meta">
            Added <time dateTime={new Date(document.createdAt).toISOString()}>{formatDate(document.createdAt)}</time>
            {' · '}Kept until <time dateTime={new Date(document.expiresAt).toISOString()}>{formatDate(document.expiresAt)}</time>
          </p>
        </div>
        <span className={`wallet-status wallet-status-${status}`}>{statusLabel[status]}</span>
      </div>
      {isReading(document) && <p className="wallet-reading"><span className="wallet-spinner" aria-hidden="true" />Reading your document…</p>}
      {status === 'failed' && <p className="wallet-error">{failureMessage(document.failureCode)}</p>}
      {status === 'confirmed' && <p className="wallet-meta">Saved to your profile</p>}
      <div className="wallet-actions">
        {hasPhotos && (
          <button type="button" className="wallet-secondary" aria-expanded={viewing} aria-label={`${viewing ? 'Hide' : 'View'} photos of ${name}`}
            onClick={() => setViewing(value => !value)}>{viewing ? 'Hide photos' : 'View photos'}</button>
        )}
        {status === 'stored' && <button type="button" className="wallet-primary" disabled={busy} aria-label={`Execute ${name}`} onClick={onExecute}>Execute</button>}
        {status === 'completed' && <button type="button" className="wallet-primary" ref={reviewRef} aria-label={`Review details of ${name}`} onClick={onReview}>Review details</button>}
        {canDiscard && (asking ? (
          <span className="wallet-confirm">
            <span>Discard this document?</span>
            <button type="button" className="danger" disabled={busy} aria-label={`Confirm discard of ${name}`} onClick={() => { setAsking(false); onDiscard() }}>Discard</button>
            <button type="button" onClick={() => setAsking(false)}>Cancel</button>
          </span>
        ) : (
          <button type="button" className="wallet-secondary" disabled={busy} aria-label={`Discard ${name}`} onClick={() => setAsking(true)}>Discard</button>
        ))}
      </div>
      {viewing && hasPhotos && <DocumentPreview key={document.id} document={document} />}
    </li>
  )
}
