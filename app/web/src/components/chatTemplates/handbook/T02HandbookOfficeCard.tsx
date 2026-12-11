import type { HandbookOfficeCardData } from './types'
import './t02HandbookOfficeCard.css'

type SymbolName = 'office' | 'clock' | 'directions' | 'copy' | 'phone' | 'email' | 'info' | 'message' | 'map'
export function CardIcon({ name }: { name: SymbolName }) {
  const paths: Record<SymbolName, string> = {
    office: 'M4 21V7h6M10 21V3h8v18M18 10h3v11M2 21h21M13 7h2M13 11h2M13 15h2M7 11v1M7 15v1M13 21v-2h2v2',
    clock: 'M12 7v5l3 2', directions: 'm21 3-7 18-4-7-7-4 18-7ZM10 14 21 3',
    copy: 'M9 8h10a2 2 0 0 1 2 2v10a2 2 0 0 1-2 2H9a2 2 0 0 1-2-2V10a2 2 0 0 1 2-2ZM16 8V4a2 2 0 0 0-2-2H4a2 2 0 0 0-2 2v10a2 2 0 0 0 2 2h3',
    phone: 'M22 16.9v3a2 2 0 0 1-2.2 2 19.8 19.8 0 0 1-8.6-3.1 19.5 19.5 0 0 1-6-6A19.8 19.8 0 0 1 2.1 4.2 2 2 0 0 1 4.1 2h3a2 2 0 0 1 2 1.7c.1 1 .3 2 .7 2.9a2 2 0 0 1-.5 2.1L8 10a16 16 0 0 0 6 6l1.3-1.3a2 2 0 0 1 2.1-.5c.9.4 1.9.6 2.9.7a2 2 0 0 1 1.7 2Z',
    email: 'M3 4h18v16H3V4Zm0 1 9 8 9-8', info: 'M12 11v6M12 7v.1',
    message: 'M21 4H3v16l5-4h13V4', map: 'M12 21s-7-6-7-12a7 7 0 0 1 14 0c0 6-7 12-7 12ZM3 3l18 18',
  }
  return <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
    {(name === 'clock' || name === 'info') && <circle cx="12" cy="12" r="9" />}
    <path d={paths[name]} />
  </svg>
}

export function T02HandbookOfficeCard({ office }: { office: HandbookOfficeCardData }) {
  return <div className="handbook-t02-response">
    <section className="handbook-t02-card" aria-label="Handbook office details">
      <div className="handbook-t02-location" aria-label="Map unavailable; address only">
        <span className="handbook-t02-address-badge">Address only</span>
        <CardIcon name="map" /><p>Map unavailable</p>
      </div>
      <div className="handbook-t02-details">
        <div className="handbook-t02-heading"><span className="handbook-t02-office-icon"><CardIcon name="office" /></span><div><h3>{office.name}</h3><p>{office.address}</p></div></div>
        <p className="handbook-t02-hours"><CardIcon name="clock" /><span>{office.hours}</span></p>
        <div className="handbook-t02-actions">
          <button type="button" className="handbook-t02-primary" disabled aria-label="Directions unavailable"><CardIcon name="directions" />Directions</button>
          <button type="button" disabled aria-label="Copy address unavailable"><CardIcon name="copy" />Copy address</button>
        </div>
        <div className="handbook-t02-contact"><CardIcon name="phone" /><div><p>{office.phone}</p><small>Primary Registration Unit</small></div><button type="button" disabled aria-label="Copy phone unavailable"><CardIcon name="copy" /></button><button type="button" className="handbook-t02-contact-action" disabled aria-label="Call unavailable"><CardIcon name="phone" /></button></div>
        <div className="handbook-t02-contact"><CardIcon name="email" /><div><p>{office.email}</p></div><button type="button" disabled aria-label="Copy email unavailable"><CardIcon name="copy" /></button><button type="button" className="handbook-t02-contact-action" disabled aria-label="Email action unavailable"><CardIcon name="email" /></button></div>
      </div>
    </section>
  </div>
}
