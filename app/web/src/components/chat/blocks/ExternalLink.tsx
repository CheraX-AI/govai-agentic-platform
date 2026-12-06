// A link that opens in a new tab without giving the new page access to this one.
import type { ReactNode } from 'react'
import { strings } from '../../../chat/strings'

export function ExternalLink({ href, className, children }: { href: string; className?: string; children: ReactNode }) {
  return (
    <a href={href} className={className} target="_blank" rel="noopener noreferrer">
      {children}<span className="sr-only"> {strings.opensNewTab}</span>
    </a>
  )
}
