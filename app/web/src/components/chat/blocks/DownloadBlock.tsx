// Official forms and documents to download; only validated gov.lk addresses become links.
import { useId } from 'react'
import { strings } from '../../../chat/strings'
import type { DownloadBlock as Downloads } from '../../../chat/types'
import { safeBlockUrl } from '../../../../../shared/chat/blocks.ts'
import { ExternalLink } from './ExternalLink'

export function DownloadBlock({ block }: { block: Downloads }) {
  const heading = useId()
  return (
    <section className="block block-download" aria-labelledby={heading}>
      <h3 id={heading}>{strings.downloads}</h3>
      <ul>
        {block.items.map((file, index) => {
          const url = safeBlockUrl(file.url)
          const details = [file.file_type, file.size].filter(Boolean).join(' · ')
          return (
            <li key={index}>
              {url ? <ExternalLink href={url}>{file.title}</ExternalLink> : <span>{file.title}</span>}
              {details && <span className="block-muted"> ({details})</span>}
              {file.description && <p className="block-muted">{file.description}</p>}
            </li>
          )
        })}
      </ul>
    </section>
  )
}
