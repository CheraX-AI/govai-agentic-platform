// Public page that shows one legal document with its table of contents.
import { useEffect, useRef } from 'react'
import { Brand } from '../components/Brand'
import { legalDocuments } from '../legal/documents'
import { LegalLinks } from '../legal/LegalLinks'
import type { LegalPath, LegalSection } from '../legal/types'
import '../styles/legal.css'

function SectionBody({ section }: { section: LegalSection }) {
  return <>
    {section.paragraphs?.map(text => <p key={text}>{text}</p>)}
    {section.email && <p className="legal-email">Email: <a href={`mailto:${section.email}`}>{section.email}</a></p>}
    {section.items && <ul>{section.items.map(text => <li key={text}>{text}</li>)}</ul>}
    {section.table && <div className="legal-table" role="region" aria-label={section.table.caption} tabIndex={0}>
      <table>
        <caption className="sr-only">{section.table.caption}</caption>
        <thead><tr>{section.table.columns.map(column => <th key={column} scope="col">{column}</th>)}</tr></thead>
        <tbody>{section.table.rows.map(row => <tr key={row[0]}>
          {row.map((cell, index) => index === 0 ? <th key={cell} scope="row"><code>{cell}</code></th> : <td key={cell}>{cell}</td>)}
        </tr>)}</tbody>
      </table>
    </div>}
    {section.note && <p className="legal-note">{section.note}</p>}
  </>
}

export default function LegalPage({ path }: { path: LegalPath }) {
  const document_ = legalDocuments[path]
  const heading = useRef<HTMLHeadingElement>(null)

  // Each document opens at its top, unless the address points to one section.
  useEffect(() => {
    if (!location.hash) {
      scrollTo(0, 0)
      heading.current?.focus()
    }
  }, [path])

  return <div className="legal-page">
    <header className="legal-header">
      <a className="legal-home" href="/login" aria-label="GovAI home"><Brand /></a>
      <a className="legal-back" href="/login">Back to GovAI</a>
    </header>
    <main className="legal-main">
      <article aria-labelledby="legal-title">
        <p className="legal-eyebrow">Legal</p>
        <h1 id="legal-title" tabIndex={-1} ref={heading}>{document_.title}</h1>
        <p className="legal-updated">Last updated: {document_.updated}</p>
        <p className="legal-summary">{document_.summary}</p>
        <nav className="legal-contents" aria-labelledby="legal-contents-heading">
          <h2 id="legal-contents-heading">On this page</h2>
          <ol>{document_.sections.map(section => <li key={section.id}><a href={`#${section.id}`}>{section.heading}</a></li>)}</ol>
        </nav>
        {document_.sections.map((section, index) => <section key={section.id} id={section.id} aria-labelledby={`${section.id}-heading`}>
          <h2 id={`${section.id}-heading`}>{index + 1}. {section.heading}</h2>
          <SectionBody section={section} />
        </section>)}
      </article>
    </main>
    <footer className="legal-footer"><LegalLinks current={path} /></footer>
  </div>
}
