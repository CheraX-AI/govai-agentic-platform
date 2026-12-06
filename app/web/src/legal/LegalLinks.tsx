// Footer links to the legal documents, with the copyright line.
import { legalLinks } from './documents'
import type { LegalPath } from './types'
import '../styles/legal.css'

const year = new Date().getFullYear()

export function LegalLinks({ newTab = false, current, showLinks = true }: { newTab?: boolean; current?: LegalPath; showLinks?: boolean }) {
  // A new tab keeps unsaved form input on the page the reader came from.
  const target = newTab ? { target: '_blank', rel: 'noopener noreferrer' } : {}
  return <div className="legal-links">
    {showLinks && <nav aria-label="Legal">
      <ul>
        {legalLinks.map(link => <li key={link.path}>
          <a href={link.path} {...target} aria-current={link.path === current ? 'page' : undefined}>
            {link.label}{newTab && <span className="sr-only"> (opens in a new tab)</span>}
          </a>
        </li>)}
      </ul>
    </nav>}
    <p>© {year} GovAI. All rights reserved.</p>
  </div>
}
