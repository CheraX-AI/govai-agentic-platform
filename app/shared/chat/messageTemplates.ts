export type ChatSource = { number: number; title: string; page?: number; url?: string };
const utf8Length = (value: string) => new TextEncoder().encode(value).length;

export type TemplateItem = { id: string; source_numbers?: number[] };
type CommonBlock = TemplateItem & { title?: string };
export type MessageBlock = CommonBlock & (
  | { type: 'text'; markdown: string }
  | { type: 'procedure'; steps: (TemplateItem & { title: string; detail: string })[] }
  | { type: 'checklist'; items: (TemplateItem & { text: string })[] }
  | { type: 'table'; columns: { id: string; label: string }[]; rows: string[][]; caption?: string }
  | { type: 'notice'; severity: 'info' | 'warning'; text: string; date?: string; date_label?: string }
  | { type: 'faq'; items: (TemplateItem & { question: string; answer: string })[] }
);
export type MessagePresentation = { version: 1; blocks: MessageBlock[] };
type RecordValue = Record<string, unknown>;
const record = (v: unknown): v is RecordValue => !!v && typeof v === 'object' && !Array.isArray(v);
const keys = (v: RecordValue, allowed: string[]) => Object.keys(v).every(key => allowed.includes(key));
function text(v: unknown, max: number): v is string {
  if (typeof v !== 'string' || !v.trim() || [...v].length > max) return false;
  for (let i = 0; i < v.length; i++) {
    const code = v.charCodeAt(i);
    if (code >= 0xd800 && code <= 0xdbff) {
      const next = v.charCodeAt(++i);
      if (!(next >= 0xdc00 && next <= 0xdfff)) return false;
    } else if (code >= 0xdc00 && code <= 0xdfff) return false;
  }
  return true;
}
const list = (v: unknown, max: number): v is unknown[] => Array.isArray(v) && v.length > 0 && v.length <= max;
function identity(v: unknown, seen: Set<string>): boolean {
  if (typeof v !== 'string' || !/^[A-Za-z0-9_-]{1,64}$/.test(v) || seen.has(v)) return false;
  seen.add(v); return true;
}
function references(v: unknown, numbers: Set<number>): boolean {
  return v === undefined || (Array.isArray(v) && v.length <= 20 && new Set(v).size === v.length && v.every(n => Number.isInteger(n) && numbers.has(n)));
}
function date(v: unknown): boolean {
  if (typeof v !== 'string' || !/^\d{4}-\d{2}-\d{2}$/.test(v)) return false;
  const parsed = new Date(v + 'T00:00:00Z');
  return Number.isFinite(parsed.getTime()) && parsed.toISOString().slice(0, 10) === v;
}

// Keep synchronized with GA-302. Returns a detached allowlisted value. An invalid
// extension never makes the complete legacy answer unavailable.
export function parsePresentation(value: unknown, sources: ChatSource[]): MessagePresentation | undefined {
  if (!record(value) || !keys(value, ['version', 'blocks']) || value.version !== 1 || !list(value.blocks, 20)) return;
  const numbers = new Set(sources.map(s => s.number));
  const ids = new Set<string>();
  for (const block of value.blocks) {
    if (!record(block) || !identity(block.id, ids) || !references(block.source_numbers, numbers) || (block.title !== undefined && !text(block.title, 200))) return;
    let extra: string[];
    switch (block.type) {
      case 'text':
        extra = ['markdown']; if (!text(block.markdown, 4000)) return; break;
      case 'notice':
        extra = ['severity', 'text', 'date', 'date_label'];
        if (!['info', 'warning'].includes(String(block.severity)) || !text(block.text, 4000)) return;
        if ((block.date !== undefined || block.date_label !== undefined) && (!date(block.date) || !text(block.date_label, 200))) return;
        break;
      case 'procedure': case 'checklist': case 'faq': {
        const field = block.type === 'procedure' ? 'steps' : 'items'; extra = [field];
        const items = block[field]; if (!list(items, 20)) return;
        const itemIDs = new Set<string>();
        const required = block.type === 'procedure' ? ['title', 'detail'] : block.type === 'faq' ? ['question', 'answer'] : ['text'];
        for (const item of items) {
          if (!record(item) || !keys(item, ['id', 'source_numbers', ...required]) || !identity(item.id, itemIDs) || !references(item.source_numbers, numbers)) return;
          if (required.some(key => !text(item[key], key === 'title' || key === 'question' ? 200 : 4000))) return;
        }
        break;
      }
      case 'table': {
        extra = ['columns', 'rows', 'caption'];
        if (!list(block.columns, 8) || !list(block.rows, 30) || (block.caption !== undefined && !text(block.caption, 4000))) return;
        const columnIDs = new Set<string>();
        for (const col of block.columns) if (!record(col) || !keys(col, ['id', 'label']) || !identity(col.id, columnIDs) || !text(col.label, 200)) return;
        const width = block.columns.length;
        if (block.rows.some(row => !list(row, 8) || row.length !== width || row.some(cell => !text(cell, 500)))) return;
        break;
      }
      default: return;
    }
    if (!keys(block, ['id', 'type', 'title', 'source_numbers', ...extra])) return;
  }
  try {
    const encoded = JSON.stringify(value);
    if (utf8Length(encoded) > 65536) return;
    return JSON.parse(encoded) as MessagePresentation;
  } catch { return; }
}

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

// Plain Markdown/text for copying the displayed guidance, including evidence.
// Unknown presentation uses only the legacy answer, never unvalidated fields.
export function responseCopyText(answer: string, presentation: unknown, sources: ChatSource[] = []): string {
  const validated = parsePresentation(presentation, sources);
  const refs = (numbers?: number[]) => numbers?.length ? ` ${numbers.map(number => `[${number}]`).join(' ')}` : '';
  const structured = validated?.blocks.map(block => {
    const title = block.title ? `${block.title}\n` : '';
    let body: string;
    switch (block.type) {
      case 'text': body = block.markdown; break;
      case 'procedure': body = block.steps.map((step, i) => `${i + 1}. ${step.title}\n${step.detail}${refs(step.source_numbers)}`).join('\n'); break;
      case 'checklist': body = block.items.map(item => `- ${item.text}${refs(item.source_numbers)}`).join('\n'); break;
      case 'table': {
        const cell = (value: string) => value.replace(/\|/g, '\\|').replace(/\r?\n/g, ' ');
        const row = (values: string[]) => `| ${values.map(cell).join(' | ')} |`;
        body = `${block.caption ? block.caption + '\n' : ''}${[row(block.columns.map(column => column.label)), row(block.columns.map(() => '---')), ...block.rows.map(row)].join('\n')}`;
        break;
      }
      case 'notice': body = `${block.severity}: ${block.text}${block.date ? `\n${block.date_label}: ${block.date}` : ''}`; break;
      case 'faq': body = block.items.map(item => `${item.question}\n${item.answer}${refs(item.source_numbers)}`).join('\n\n'); break;
    }
    return title + body + refs(block.source_numbers);
  }).join('\n\n');
  return `${answer}${structured && structured !== answer ? `\n\n${structured}` : ''}${sources.length ? '\n\nSources\n' + sources.map(source => `[${source.number}] ${source.title}${source.page ? ` — Page ${source.page}` : ''}${source.url ? `\n${source.url}` : ''}`).join('\n') : ''}`;
}
