// Wallet page: the citizen's stored documents, Execute, review and discard.
import { useEffect, useId, useRef, useState } from 'react'
import { useAuth } from '../auth/AuthContext'
import { DocumentCard } from '../components/wallet/DocumentCard'
import { DocumentReview } from '../components/wallet/DocumentReview'
import { DocumentUploadForm } from '../components/wallet/DocumentUploadForm'
import { useWallet } from '../documents/useWallet'
import type { WalletService } from '../documents/useWallet'
import type { DocumentType } from '../services/documentApi'
import '../styles/wallet.css'

const OPEN = ['stored', 'pending', 'processing', 'completed']

export default function WalletPage({ service }: { service?: WalletService }) {
  const { retry } = useAuth()
  const rejected = () => { void retry({ background: true }) }
  const wallet = useWallet(service, rejected)
  const { items, load, notice, busy, slow, consentVersion } = wallet
  const [adding, setAdding] = useState(false)
  const [reviewing, setReviewing] = useState<string>()
  const panel = useId()
  const buttons = useRef(new Map<string, HTMLButtonElement | null>())
  const returnTo = useRef<string | undefined>(undefined)
  const heading = useRef<HTMLHeadingElement>(null)
  const openTypes = items.filter(item => OPEN.includes(item.status)).map(item => item.documentType) as DocumentType[]

  // Leaving the review puts focus back on the card's button, or the heading when it is gone.
  useEffect(() => {
    if (reviewing !== undefined || !returnTo.current) return
    const target = buttons.current.get(returnTo.current) ?? heading.current
    returnTo.current = undefined
    target?.focus()
  }, [reviewing, items])

  function leaveReview() {
    returnTo.current = reviewing
    setReviewing(undefined)
  }

  return (
    <section className="wallet-page" aria-labelledby="wallet-heading">
      <header className="wallet-heading">
        <div>
          <h1 id="wallet-heading" ref={heading} tabIndex={-1}>Wallet</h1>
          <p>Keep your NIC and birth certificate here. Press Execute to let GovAI read a document, then check and confirm the details to save them to your profile.</p>
        </div>
        {!reviewing && (
          <button type="button" className="wallet-add" aria-expanded={adding} aria-controls={panel} onClick={() => setAdding(value => !value)}>
            Add document
          </button>
        )}
      </header>
      <p className="wallet-notice" role="status">{notice}</p>

      {reviewing ? (
        <DocumentReview id={reviewing} onSessionRejected={rejected}
          onBack={leaveReview}
          onDiscarded={() => { wallet.setNotice('Document discarded.'); leaveReview(); wallet.refresh() }}
          onConfirmed={result => {
            wallet.setNotice(`Saved ${result.savedFields.length} ${result.savedFields.length === 1 ? 'detail' : 'details'} to your profile.`)
            leaveReview()
            wallet.refresh()
          }} />
      ) : (
        <>
          {adding && (
            <section id={panel} className="wallet-panel" aria-labelledby={`${panel}-title`}>
              <h2 id={`${panel}-title`}>Add a document</h2>
              <DocumentUploadForm consentVersion={consentVersion} openTypes={openTypes} submitLabel="Save to Wallet"
                onSubmit={async input => { await wallet.upload({ ...input, consentVersion: consentVersion ?? '', execute: false }); setAdding(false) }} />
            </section>
          )}
          {load.status === 'loading' && (
            <ul className="wallet-skeleton" aria-label="Loading your documents" aria-busy="true">
              {[0, 1, 2].map(index => <li key={index} />)}
            </ul>
          )}
          {load.status === 'error' && (
            <div className="wallet-state">
              <h2>{load.unavailable ? 'The Wallet is not available yet' : 'We couldn’t load your Wallet'}</h2>
              <p>{load.message}</p>
              {!load.unavailable && <button type="button" onClick={wallet.refresh}>Try again</button>}
            </div>
          )}
          {load.status === 'ready' && !items.length && (
            <div className="wallet-state">
              <h2>Your Wallet is empty</h2>
              <p>Add your NIC or birth certificate to fill your applications faster.</p>
              <button type="button" onClick={() => setAdding(true)}>Add document</button>
            </div>
          )}
          {load.status === 'ready' && items.length > 0 && (
            <ul className="wallet-list">
              {items.map(item => (
                <DocumentCard key={item.id} document={item} busy={busy === item.id}
                  reviewRef={element => { buttons.current.set(item.id, element) }}
                  onExecute={() => void wallet.execute(item.id)}
                  onDiscard={() => void wallet.discard(item.id)}
                  onReview={() => setReviewing(item.id)} />
              ))}
            </ul>
          )}
          {slow && (
            <p className="wallet-notice">This is taking longer than usual. <button type="button" onClick={wallet.refresh}>Refresh</button></p>
          )}
        </>
      )}
    </section>
  )
}
