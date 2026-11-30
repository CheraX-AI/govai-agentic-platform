import { useEffect, useRef, useState } from 'react'
import type { MouseEvent, ReactNode } from 'react'
import type { ChatSource } from '../../services/chatApi'
import { parsePresentation, parseSafeMarkdown } from '../../services/messageTemplates'
import type { MessageBlock } from '../../services/messageTemplates'
import { SourceEvidence } from './SourceEvidence'
import '../../styles/messageTemplates.css'

export function MessageTemplates({ answer, presentation, sources = [], children }: {
  answer: string; presentation?: unknown; sources?: ChatSource[]; children?: ReactNode
}) {
  const validated = parsePresentation(presentation, sources)
  const [panel, setPanel] = useState<number | 'copy' | null>(null)
  const [notice, setNotice] = useState('')
  const dialog = useRef<HTMLDialogElement>(null)
  const returnFocus = useRef<HTMLElement | null>(null)
  useEffect(() => {
    const node = dialog.current
    if (panel === null || !node) return
    node.showModal()
    return () => { node.close(); returnFocus.current?.focus() }
  }, [panel])
  function open(event: MouseEvent<HTMLElement>, value: number | 'copy') {
    returnFocus.current = event.currentTarget
    setPanel(value)
  }
  function refs(numbers?: number[]) {
    return numbers?.length ? <div className="template-citations">{numbers.map(number => <button type="button" key={number} onClick={event => open(event, number)} aria-label={`Open source ${number}`}>[{number}]</button>)}</div> : null
  }
  function markers(value: string): ReactNode {
    const parts = value.split(/(\[\d{1,3}\])/g)
    if (parts.length > 300) return value
    return parts.map((part, index) => {
      const marker = /^\[([1-9]\d{0,2})\]$/.exec(part)
      const source = marker ? sources.find(item => item.number === Number(marker[1])) : undefined
      if (source) return <button type="button" className="template-inline-citation" key={index} onClick={event => open(event, source.number)} aria-label={`Open source ${source.number}: ${source.title}`}>{part}</button>
      return /^\[\d{1,3}\]$/.test(part) ? <span key={index} className="template-missing-citation" aria-label={`Source ${part.slice(1, -1)} unavailable`} title="Source information is unavailable">{part}</span> : part
    })
  }
  function inline(value: string): ReactNode {
    // Raw HTML and links remain React text. Destination validation is GA-289.
    const readable = value.replace(/\[([^\]\n]+)\]\(([^)\n]+)\)/g, '$1 ($2)')
    const parts = readable.split(/(\*\*[^*\n]+\*\*)/g)
    if (parts.length > 300) return readable
    return parts.map((part, index) => {
      if (part.startsWith('**') && part.endsWith('**')) return <strong key={index}>{markers(part.slice(2, -2))}</strong>
      return <span key={index}>{markers(part)}</span>
    })
  }
  function table(columns: string[], rows: string[][], caption?: string) {
    return <div className="template-table-scroll" tabIndex={0} role="region" aria-label={caption || 'Guidance table. Scroll horizontally for all columns.'}><table><caption>{caption || 'Guidance table'}</caption><thead><tr>{columns.map((column, index) => <th scope="col" key={index}>{inline(column)}</th>)}</tr></thead><tbody>{rows.map((row, index) => <tr key={index}>{row.map((cell, i) => <td key={i}>{inline(cell)}</td>)}</tr>)}</tbody></table></div>
  }
  function markdown(value: string) {
    const parts = parseSafeMarkdown(value)
    const nodes: ReactNode[] = []
    for (let i = 0; i < parts.length; i++) {
      const part = parts[i]
      if (part.kind === 'table') nodes.push(<div key={i}>{table(part.columns, part.rows)}</div>)
      else if (part.kind === 'heading') nodes.push(<h3 key={i} aria-level={Math.min(6, (part.level ?? 1) + 1)}>{inline(part.text)}</h3>)
      else if (part.kind === 'list') {
        const ordered = /^\s*\d+[.)] /.test(part.text)
        const items: ReactNode[] = []
        const start = Number(/^\s*(\d+)/.exec(part.text)?.[1] ?? 1)
        const key = i
        while (i < parts.length) {
          const entry = parts[i]
          if (entry.kind !== 'list' || /^\s*\d+[.)] /.test(entry.text) !== ordered) break
          items.push(<li key={i} value={ordered ? Number(/^\s*(\d+)/.exec(entry.text)?.[1] ?? 1) : undefined}>{inline(entry.text.replace(/^\s*(?:[-*+] |\d+[.)] )/, ''))}</li>)
          i++
        }
        i--
        nodes.push(ordered ? <ol key={key} start={start}>{items}</ol> : <ul key={key}>{items}</ul>)
      } else nodes.push(<p key={i}>{inline(part.text)}</p>)
    }
    return nodes
  }
  function block(value: MessageBlock) {
    return <section key={value.id} className={value.type === 'text' ? 'template-text' : 'template-card'}>
      {value.title && <h3>{inline(value.title)}</h3>}
      {value.type === 'text' && markdown(value.markdown)}
      {value.type === 'procedure' && <ol className="template-steps">{value.steps.map((step, index) => <li key={step.id}><span className="template-step-number" aria-hidden="true">{index + 1}</span><div><h4>{inline(step.title)}</h4>{markdown(step.detail)}{refs(step.source_numbers)}</div></li>)}</ol>}
      {value.type === 'checklist' && <ul className="template-checklist">{value.items.map(item => <li key={item.id}><span aria-hidden="true">□</span><div>{inline(item.text)}{refs(item.source_numbers)}</div></li>)}</ul>}
      {value.type === 'table' && table(value.columns.map(column => column.label), value.rows, value.caption)}
      {value.type === 'notice' && <div className={`template-notice ${value.severity}`}><strong>{value.severity === 'warning' ? 'Warning' : 'Information'}</strong><p>{inline(value.text)}</p>{value.date && <p>{value.date_label}: <time dateTime={value.date}>{value.date}</time></p>}</div>}
      {value.type === 'faq' && value.items.map(item => <div key={item.id} className="template-faq"><h4>{inline(item.question)}</h4>{markdown(item.answer)}{refs(item.source_numbers)}</div>)}
      {refs(value.source_numbers)}
    </section>
  }
  const structuredText = validated?.blocks.map(value => {
    const title = value.title ? `${value.title}\n` : ''
    switch (value.type) {
      case 'text': return title + value.markdown
      case 'procedure': return title + value.steps.map((step, i) => `${i + 1}. ${step.title}\n${step.detail}`).join('\n')
      case 'checklist': return title + value.items.map(item => `- ${item.text}`).join('\n')
      case 'table': return title + [value.columns.map(column => column.label), ...value.rows].map(row => row.join(' | ')).join('\n')
      case 'notice': return `${title}${value.severity}: ${value.text}${value.date ? `\n${value.date_label}: ${value.date}` : ''}`
      case 'faq': return title + value.items.map(item => `${item.question}\n${item.answer}`).join('\n\n')
    }
  }).join('\n\n')
  const copyText = `${answer}${structuredText && structuredText !== answer ? `\n\n${structuredText}` : ''}${sources.length ? '\n\nSources\n' + sources.map(source => `[${source.number}] ${source.title}${source.page ? ` — Page ${source.page}` : ''}${source.url ? `\n${source.url}` : ''}`).join('\n') : ''}`
  async function copy(event: MouseEvent<HTMLButtonElement>) {
    returnFocus.current = event.currentTarget
    try { await navigator.clipboard.writeText(copyText); setNotice('Response copied.') }
    catch { setPanel('copy'); setNotice('Select and copy the response text below.') }
  }
  return <div className="message-templates">
    <div className="template-bubble">{validated ? validated.blocks.map(block) : markdown(answer)}{children}
      {sources.length > 0 && <section className="template-sources" aria-label="Source references"><h3>Source references</h3>{sources.map(source => <button key={source.number} type="button" onClick={event => open(event, source.number)} aria-label={`Open source ${source.number}: ${source.title}`}><span>[{source.number}]</span> {source.title}{source.page ? ` · p. ${source.page}` : ''}</button>)}</section>}
      {!sources.length && <p className="template-evidence-unavailable">No source information was returned with this answer.</p>}
    </div>
    <div className="template-controls"><button type="button" onClick={event => void copy(event)}>Copy response</button><span role="status">{notice}</span></div>
    <dialog ref={dialog} className="template-dialog" aria-label={panel === 'copy' ? 'Copy response' : 'Source information'} onCancel={event => { event.preventDefault(); setPanel(null) }} onKeyDown={event => {
      if (event.key !== 'Tab') return
      const controls = [...event.currentTarget.querySelectorAll<HTMLElement>('button:not(:disabled),textarea,input,select,a[href],[tabindex="0"]')]
      const first = controls[0], last = controls.at(-1)
      if (event.shiftKey && document.activeElement === first && last) { event.preventDefault(); last.focus() }
      else if (!event.shiftKey && document.activeElement === last && first) { event.preventDefault(); first.focus() }
    }}>
      <button type="button" className="template-dialog-close" onClick={() => setPanel(null)} autoFocus>Close</button>
      {panel === 'copy' ? <><h2>Copy response</h2><p>Select the text and copy it.</p><textarea aria-label="Response text to copy" readOnly value={copyText} onFocus={event => event.currentTarget.select()} /></> : typeof panel === 'number' ? <SourceEvidence number={panel} sources={sources} onSelect={setPanel} /> : null}
    </dialog>
  </div>
}
