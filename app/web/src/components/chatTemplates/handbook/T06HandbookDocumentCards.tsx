import type { HandbookDocumentCardData } from './types'
import './t06HandbookDocumentCards.css'

function DocumentIcon({ name }: { name: 'file' | 'view' | 'download' | 'location' }) {
  return <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
    {name === 'file' ? <path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8l-6-6ZM14 2v6h6M8 12h8M8 16h8M8 8h1" /> : name === 'view' ? <><path d="M2 12s4-7 10-7 10 7 10 7-4 7-10 7S2 12 2 12Z" /><circle cx="12" cy="12" r="3" /></> : name === 'download' ? <path d="M12 3v12m-5-5 5 5 5-5M4 15v6h16v-6" /> : <><path d="M12 22s7-7 7-13A7 7 0 0 0 5 9c0 6 7 13 7 13Z" /><circle cx="12" cy="9" r="2" /></>}
  </svg>
}

export function T06HandbookDocumentCards({ cards }: { cards: HandbookDocumentCardData[] }) {
  return <section className="handbook-t06-documents handbook-t02-response" aria-label="TIN forms and PDFs">
    {cards.map(card => <article className="handbook-t06-card" key={card.id} aria-label={card.title}>
      <div className="handbook-t06-heading"><span className="handbook-t06-symbol"><DocumentIcon name="file" /></span><div><h3>{card.title}</h3><p>{card.code}</p><div className="handbook-t06-tags"><span>{card.file_type}</span><span>{card.language}</span></div></div></div>
      {card.submission && <p className="handbook-t06-submission"><DocumentIcon name="location" /><span>{card.submission}</span></p>}
      <div className="handbook-t06-actions"><button type="button" disabled aria-label={`View ${card.code} unavailable`}><DocumentIcon name="view" />View</button><button type="button" disabled aria-label={`Download ${card.code} unavailable`}><DocumentIcon name="download" />Download</button></div>
    </article>)}
  </section>
}
