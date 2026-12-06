// Contact details for a government office; links only for validated gov.lk, map and email addresses.
import { useId } from 'react'
import { strings } from '../../../chat/strings'
import type { OfficeDetailsBlock as Office } from '../../../chat/types'
import { safeBlockUrl, safeEmail } from '../../../../../shared/chat/blocks.ts'
import { ExternalLink } from './ExternalLink'

export function OfficeDetailsBlock({ block }: { block: Office }) {
  const heading = useId()
  const website = safeBlockUrl(block.website)
  const map = safeBlockUrl(block.map_url, true)
  const email = safeEmail(block.email)
  const dial = block.phone?.replace(/[^\d+]/g, '')
  return (
    <section className="block block-office" aria-labelledby={heading}>
      <h3 id={heading}>{block.name}</h3>
      <dl>
        {block.address && <><dt>{strings.address}</dt><dd>{block.address}</dd></>}
        {block.phone && <><dt>{strings.phone}</dt><dd>{dial ? <a href={`tel:${dial}`}>{block.phone}</a> : block.phone}</dd></>}
        {block.email && <><dt>{strings.email}</dt><dd>{email ? <a href={`mailto:${email}`}>{block.email}</a> : block.email}</dd></>}
        {block.hours && <><dt>{strings.hours}</dt><dd>{block.hours}</dd></>}
        {website && <><dt>{strings.website}</dt><dd><ExternalLink href={website}>{new URL(website).hostname}</ExternalLink></dd></>}
      </dl>
      {map && <ExternalLink href={map} className="block-action">{strings.map}</ExternalLink>}
    </section>
  )
}
