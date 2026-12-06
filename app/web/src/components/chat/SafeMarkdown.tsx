// Renders the bounded Markdown subset as React text: headings, lists, bold and tables, never HTML.
import type { ReactNode } from 'react'
import { parseSafeMarkdown, readableMarkdownLinks } from '../../services/messageTemplates'
import { ScrollableRegion } from '../ScrollableRegion'

function inline(value: string): ReactNode {
  // Links stay readable text; destinations are never turned into actions.
  const readable = readableMarkdownLinks(value)
  const parts = readable.split(/(\*\*[^*\n]+\*\*)/g)
  if (parts.length > 300) return readable
  return parts.map((part, index) => part.startsWith('**') && part.endsWith('**') && part.length > 4
    ? <strong key={index}>{part.slice(2, -2)}</strong>
    : <span key={index}>{part}</span>)
}

function table(columns: string[], rows: string[][]) {
  return (
    <ScrollableRegion className="template-table-scroll" axis="horizontal" label="Guidance table. Scroll horizontally for all columns.">
      <table>
        <caption>Guidance table</caption>
        <thead><tr>{columns.map((column, index) => <th scope="col" key={index}>{inline(column)}</th>)}</tr></thead>
        <tbody>{rows.map((row, index) => <tr key={index}>{row.map((cell, i) => <td key={i}>{inline(cell)}</td>)}</tr>)}</tbody>
      </table>
    </ScrollableRegion>
  )
}

const ordered = (text: string) => /^\s*\d+[.)] /.test(text)
const number = (text: string) => Number(/^\s*(\d+)/.exec(text)?.[1] ?? 1)

export function SafeMarkdown({ text }: { text: string }) {
  const parts = parseSafeMarkdown(text)
  const nodes: ReactNode[] = []
  for (let i = 0; i < parts.length; i++) {
    const part = parts[i]
    if (part.kind === 'table') nodes.push(<div key={i}>{table(part.columns, part.rows)}</div>)
    else if (part.kind === 'heading') nodes.push(<h3 key={i} aria-level={Math.min(6, (part.level ?? 1) + 1)}>{inline(part.text)}</h3>)
    else if (part.kind === 'list') {
      // Consecutive list lines of the same kind form one list.
      const isOrdered = ordered(part.text)
      const items: ReactNode[] = []
      const key = i
      while (i < parts.length) {
        const entry = parts[i]
        if (entry.kind !== 'list' || ordered(entry.text) !== isOrdered) break
        items.push(<li key={i} value={isOrdered ? number(entry.text) : undefined}>{inline(entry.text.replace(/^\s*(?:[-*+] |\d+[.)] )/, ''))}</li>)
        i++
      }
      i--
      nodes.push(isOrdered ? <ol key={key} start={number(part.text)}>{items}</ol> : <ul key={key}>{items}</ul>)
    } else nodes.push(<p key={i}>{inline(part.text)}</p>)
  }
  return <>{nodes}</>
}
