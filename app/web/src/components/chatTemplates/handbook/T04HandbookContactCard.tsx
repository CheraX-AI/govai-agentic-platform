import type { HandbookContactCardData } from './types'
import { CardIcon } from './T02HandbookOfficeCard'
import './t04HandbookContactCard.css'

export function T04HandbookContactCard({ card }: { card: HandbookContactCardData }) {
  return <section className="handbook-t04-card handbook-t02-response" aria-label="IRD contact details">
    <div className="handbook-t04-heading"><span className="handbook-t02-office-icon"><CardIcon name="phone" /></span><div><h3>{card.name}</h3><p>{card.subtitle}</p></div></div>
    {card.contacts.map(contact => <div className="handbook-t02-contact handbook-t04-row" key={contact.id}>
      <CardIcon name={contact.kind} /><div><p>{contact.value}</p><small>{contact.label}</small></div>
      <button type="button" disabled aria-label={`Copy ${contact.value} unavailable`}><CardIcon name="copy" /></button>
      <button type="button" className="handbook-t02-contact-action" disabled aria-label={`${contact.kind === 'phone' ? 'Call' : 'Email'} ${contact.value} unavailable`}><CardIcon name={contact.kind} /></button>
    </div>)}
  </section>
}
