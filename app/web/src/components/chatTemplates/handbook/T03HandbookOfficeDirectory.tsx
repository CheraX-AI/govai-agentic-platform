import type { HandbookRegionalOffice } from './types'
import { CardIcon } from './T02HandbookOfficeCard'
import './t03HandbookOfficeDirectory.css'

export function T03HandbookOfficeDirectory({ offices }: { offices: HandbookRegionalOffice[] }) {
  return <section className="handbook-t03-directory handbook-t02-response" aria-label="Regional office directory">
    {offices.map(office => <article className="handbook-t03-office" key={office.id} aria-label={office.name}>
      <div className="handbook-t03-heading"><h3>{office.name}</h3><span>Address only</span></div>
      <p className="handbook-t03-address">{office.address}</p>
      <div className="handbook-t03-contact"><CardIcon name="phone" /><p>{office.phone}</p>
        <button type="button" className="handbook-t02-contact-action" disabled aria-label={`Call ${office.name} unavailable`}><CardIcon name="phone" /></button>
        <button type="button" disabled aria-label={`Search ${office.name} in maps unavailable`}><CardIcon name="map" />Search in Maps</button>
      </div>
    </article>)}
  </section>
}
