import type { HandbookWebsiteCardData } from './types'
import { CardIcon } from './T02HandbookOfficeCard'
import './t05HandbookWebsiteCards.css'

function WebsiteIcon({ name }: { name: 'globe' | 'lock' | 'external' }) {
  return <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
    {name === 'globe' ? <><circle cx="12" cy="12" r="9" /><ellipse cx="12" cy="12" rx="4" ry="9" /><path d="M3 12h18" /></> : name === 'lock' ? <><rect x="4" y="10" width="16" height="11" rx="2" /><path d="M8 10V7a4 4 0 0 1 8 0v3" /></> : <path d="M14 3h7v7M21 3 10 14M10 5H5a2 2 0 0 0-2 2v12a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-5" />}
  </svg>
}

export function T05HandbookWebsiteCards({ cards }: { cards: HandbookWebsiteCardData[] }) {
  return <section className="handbook-t05-websites handbook-t02-response" aria-label="IRD website details">
    {cards.map((card, index) => <article className="handbook-t05-card" key={card.id} aria-label={card.title}>
      <div className="handbook-t05-heading"><span className="handbook-t05-symbol"><WebsiteIcon name="globe" /></span><div><h3>{card.title}</h3><p>{card.description}</p></div></div>
      <div className="handbook-t05-domain"><WebsiteIcon name="lock" /><span>{new URL(card.url).hostname}</span><small>gov.lk</small></div>
      <div className="handbook-t05-actions"><button type="button" className={index === 0 ? 'handbook-t05-primary' : ''} disabled aria-label={`Open ${card.title} unavailable`}><WebsiteIcon name="external" />Open official site</button><button type="button" disabled aria-label={`Copy ${card.title} URL unavailable`}><CardIcon name="copy" /></button></div>
    </article>)}
  </section>
}
