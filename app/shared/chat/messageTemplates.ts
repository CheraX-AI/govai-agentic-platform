export type ChatSource = { number: number; title: string; page?: number; url?: string };

export type MarkdownPart = { kind: 'paragraph' | 'heading' | 'list'; text: string; level?: number } | { kind: 'table'; columns: string[]; rows: string[][] };
// Small bounded Markdown subset, never HTML. Unsupported syntax remains visible.
function tableDivider(value: string): boolean {
  const cells = value.trim().replace(/^\|/, '').replace(/\|$/, '').split('|');
  return cells.length > 1 && cells.every(cell => /^:?-{3,}:?$/.test(cell.trim()));
}

function markdownHeading(line: string): MarkdownPart | undefined {
  let level = 0;
  while (line[level] === '#' && level < 7) level++;
  if (level < 1 || level > 6 || !/\s/.test(line[level] ?? '')) return;
  const text = line.slice(level).trimStart();
  return text ? { kind: 'heading', text, level } : undefined;
}

export function parseSafeMarkdown(value: string): MarkdownPart[] {
  if (!value.trim()) return [{ kind: 'paragraph', text: 'No answer was returned.' }];
  const lines = value.replace(/\r\n?/g, '\n').split('\n');
  if (lines.length > 600) return [{ kind: 'paragraph', text: value }];
  const result: MarkdownPart[] = [];
  const cells = (s: string) => s.trim().replace(/^\|/, '').replace(/\|$/, '').split('|').map(s => s.trim());
  let i = 0;
  while (i < lines.length) {
    const line = lines[i++];
    if (!line.trim()) continue;
    if (line.includes('|') && i < lines.length && tableDivider(lines[i])) {
      const columns = cells(line), rows: string[][] = [];
      let next = i + 1;
      while (next < lines.length && lines[next].includes('|') && lines[next].trim()) rows.push(cells(lines[next++]));
      if (columns.length <= 8 && rows.length <= 30 && rows.every(row => row.length === columns.length)) {
        result.push({ kind: 'table', columns, rows }); i = next; continue;
      }
    }
    result.push(markdownHeading(line) ?? { kind: /^\s*(?:[-*+] |\d+[.)] )/.test(line) ? 'list' : 'paragraph', text: line });
  }
  return result;
}

// Read links as inert text with a forward-only scan. Never interpret HTML or
// create an action from an unvalidated Markdown destination.
export function readableMarkdownLinks(value: string): string {
  const output: string[] = [];
  let search = 0, copied = 0;
  while (search < value.length) {
    const open = value.indexOf('[', search);
    if (open < 0) break;
    const close = value.indexOf(']', open + 1);
    if (close < 0) break;
    const label = value.slice(open + 1, close);
    search = close + 1;
    if (!label || label.includes('\n') || value[search] !== '(') continue;
    const end = value.indexOf(')', search + 1);
    if (end < 0) break;
    const destination = value.slice(search + 1, end);
    search = end + 1;
    if (!destination || destination.includes('\n')) continue;
    output.push(value.slice(copied, open), label, ' (', destination, ')');
    copied = search;
  }
  return output.join('') + value.slice(copied);
}

// Plain text for copying the answer with its sources.
export function responseCopyText(answer: string, sources: ChatSource[] = []): string {
  return `${answer}${sources.length ? '\n\nSources\n' + sources.map(source => `[${source.number}] ${source.title}${source.page ? ` — Page ${source.page}` : ''}${source.url ? `\n${source.url}` : ''}`).join('\n') : ''}`;
}
