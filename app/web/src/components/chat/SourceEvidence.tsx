import type { ChatSource } from '../../services/chatApi'

// Evidence metadata is limited to the existing API fields. A transport-valid
// HTTPS address does not establish an approved official destination (GA-289).
export function SourceEvidence({ number, sources, onSelect }: {
  number: number
  sources: ChatSource[]
  onSelect: (number: number) => void
}) {
  const source = sources.find(item => item.number === number)
  return <section className="source-evidence" aria-label={`Evidence for source ${number}`}>
    <h2>Source {number}</h2>
    {sources.length > 1 && <nav className="source-evidence-choices" aria-label="Sources for this answer">
      {sources.map(item => <button type="button" key={item.number} aria-pressed={item.number === number} aria-label={`Show source ${item.number}: ${item.title}`} onClick={() => onSelect(item.number)}>[{item.number}]</button>)}
    </nav>}
    {source ? <>
      <h3>{source.title}</h3>
      <dl><dt>Document page</dt><dd>{source.page ? `Page ${source.page}` : 'Page information is unavailable.'}</dd></dl>
      <div className="source-evidence-preview"><strong>Document preview unavailable</strong><p>The document file, excerpt, section and date were not supplied with this answer.</p></div>
      {source.url && <><h3>Source address</h3><p className="template-source-url">{source.url}</p><p>This address is shown as text because it has not been approved for opening.</p></>}
    </> : <p role="status">Source information is unavailable.</p>}
  </section>
}
