// Structured answer blocks (version 1): types and validators matching backend/pkg/chatcontract/blocks.go.

export const BLOCKS_VERSION = 1;
export const MAX_BLOCKS = 12;
export const MAX_ITEMS = 20;
export const MAX_TEXT = 2000;
export const MAX_LABEL = 300;
const MAX_URL = 2048;

export type TextBlock = { type: 'text'; text: string };
export type StepsBlock = { type: 'steps'; title?: string; items: { title?: string; text: string }[] };
export type DocumentChecklistBlock = { type: 'document_checklist'; title?: string; items: { text: string; required: boolean; note?: string }[] };
export type OfficeDetailsBlock = {
  type: 'office_details'; name: string; address?: string; phone?: string; email?: string
  hours?: string; website?: string; map_url?: string
};
export type DownloadBlock = { type: 'download'; items: { title: string; url: string; file_type?: string; description?: string; size?: string }[] };
export type FeesBlock = { type: 'fees'; title?: string; items: { label: string; amount: string; currency: string; note?: string }[]; processing_time?: string };
export type ClarificationBlock = { type: 'clarification'; question: string; options: { label: string }[] };
export type NoticeBlock = { type: 'notice'; level: 'info' | 'important' | 'warning'; title?: string; text: string };
export type FollowUpQuestionsBlock = { type: 'follow_up_questions'; items: string[] };
// A saved application draft shown as a card; it holds field labels only, the values are loaded by draft_id.
export type ApplicationDraftBlock = { type: 'application_draft'; draft_id: string; title: string; fields: { name: string; label: string }[] };

export type Block = TextBlock | StepsBlock | DocumentChecklistBlock | OfficeDetailsBlock | DownloadBlock
  | FeesBlock | ClarificationBlock | NoticeBlock | FollowUpQuestionsBlock | ApplicationDraftBlock;
export type BlockType = Block['type'];

type Fields = Record<string, unknown>;
type Rule = (value: unknown) => string;
const record = (value: unknown): value is Fields => typeof value === 'object' && value !== null && !Array.isArray(value);

// Thrown inside one block's validator; the caller drops only that block.
class Invalid extends Error {}
const fail = (): never => { throw new Invalid(); };

// Control characters (Unicode Cc); text may keep newlines and tabs, labels none.
const CONTROL = /[\u0000-\u001f\u007f-\u009f]/u;
const TEXT_CONTROL = /[\u0000-\u0008\u000b-\u001f\u007f-\u009f]/u;
// Draft cards use core-service's lowercase draft UUIDs and form field names.
const DRAFT_ID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/;
const FIELD_NAME = /^[a-z][a-z0-9_]{0,63}$/;
// The start of an HTML tag or comment.
const HTML_TAG = /<[a-zA-Z/!?]/;
// An unpaired UTF-16 surrogate, which is not valid Unicode text.
const LONE_SURROGATE = /[\uD800-\uDBFF](?![\uDC00-\uDFFF])|(?<![\uD800-\uDBFF])[\uDC00-\uDFFF]/;

// Only whitespace (Go's unicode.IsSpace) or zero-width characters, so invisible text counts as blank.
const BLANK = /^[\t\n\v\f\r \u0085\u00a0\u1680\u2000-\u200d\u2028\u2029\u202f\u205f\u2060\u3000\ufeff]*$/;

// Lengths count Unicode code points, like the backend's rune count.
function safeString(value: unknown, max: number, multiline: boolean): string {
  if (typeof value !== 'string' || BLANK.test(value) || [...value].length > max) fail();
  const text = value as string;
  if ((multiline ? TEXT_CONTROL : CONTROL).test(text) || HTML_TAG.test(text) || LONE_SURROGATE.test(text)) fail();
  return text;
}
const text: Rule = value => safeString(value, MAX_TEXT, true);
const label: Rule = value => safeString(value, MAX_LABEL, false);

// A missing or null optional field is left out; a present one must pass its rule.
const optional = (value: unknown, rule: Rule) => value == null ? undefined : rule(value);

// An object with only the allowed keys, so unknown or misspelt fields fail like the backend's strict decoder.
function fields(value: unknown, allowed: string[]): Fields {
  if (!record(value) || Object.keys(value).some(key => !allowed.includes(key))) fail();
  return value as Fields;
}
function list(value: unknown, min = 1, max = MAX_ITEMS): unknown[] {
  if (!Array.isArray(value) || value.length < min || value.length > max) fail();
  return value as unknown[];
}
// Keeps only the fields that are present, so blocks carry no undefined keys.
function present<T extends Fields>(value: T): T {
  return Object.fromEntries(Object.entries(value).filter(([, entry]) => entry !== undefined)) as T;
}

const govHost = (host: string) => host === 'gov.lk' || host.endsWith('.gov.lk');
// Each host label is 1-63 letters, digits or hyphens, and does not start or end with a hyphen.
const HOST_LABEL = /^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$/i;
const validHost = (host: string) => host.split('.').every(part => HOST_LABEL.test(part));
// Printable ASCII except backslash, with every percent escape complete.
const URL_TEXT = /^(?:[\x21-\x24\x26-\x5b\x5d-\x7e]|%[0-9a-fA-F]{2})+$/;
// A "." or ".." path segment, also written as %2e.
const DOT_SEGMENT = /\/(?:\.|%2e){1,2}(?:\/|$)/i;
// A plain address only, so a mailto link cannot carry cc, body or other parameters.
const EMAIL = /^[A-Za-z0-9._+-]+@[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)+$/;
const MAX_EMAIL = 254;

// An https address on gov.lk (or, for maps, Google Maps) read from its raw text, like the backend; undefined otherwise.
export function safeBlockUrl(value: unknown, map = false): string | undefined {
  if (typeof value !== 'string' || value.length <= 8 || value.length > MAX_URL || !URL_TEXT.test(value)) return undefined;
  if (value.slice(0, 8).toLowerCase() !== 'https://') return undefined;
  // The authority must be a bare host name: no user info, port, brackets or escapes.
  const rest = value.slice(8);
  const end = rest.search(/[/?#]/);
  const host = (end < 0 ? rest : rest.slice(0, end)).toLowerCase();
  if (!validHost(host)) return undefined;
  const path = end < 0 ? '' : rest.slice(end).split(/[?#]/, 1)[0];
  if (DOT_SEGMENT.test(path)) return undefined;
  try { new URL(value); } catch { return undefined; }
  const maps = host === 'maps.google.com' || (host === 'www.google.com' && (path === '/maps' || path.startsWith('/maps/')));
  return govHost(host) || (map && maps) ? value : undefined;
}
const govUrl: Rule = value => safeBlockUrl(value) ?? fail();
const mapUrl: Rule = value => safeBlockUrl(value, true) ?? fail();

// An email address safe to put in a mailto link; undefined otherwise.
export function safeEmail(value: unknown): string | undefined {
  if (typeof value !== 'string' || value.length > MAX_EMAIL || !EMAIL.test(value)) return undefined;
  return validHost(value.slice(value.indexOf('@') + 1)) ? value : undefined;
}
const emailAddress: Rule = value => safeEmail(label(value)) ?? fail();

const validators: { [K in BlockType]: (block: unknown) => Extract<Block, { type: K }> } = {
  text: raw => { const block = fields(raw, ['type', 'text']); return { type: 'text', text: text(block.text) }; },
  steps: raw => {
    const block = fields(raw, ['type', 'title', 'items']);
    return present({
      type: 'steps' as const, title: optional(block.title, label),
      items: list(block.items).map(entry => { const step = fields(entry, ['title', 'text']); return present({ title: optional(step.title, label), text: text(step.text) }); }),
    });
  },
  document_checklist: raw => {
    const block = fields(raw, ['type', 'title', 'items']);
    return present({
      type: 'document_checklist' as const, title: optional(block.title, label),
      items: list(block.items).map(entry => {
        const doc = fields(entry, ['text', 'required', 'note']);
        if (typeof doc.required !== 'boolean') fail();
        return present({ text: text(doc.text), required: doc.required as boolean, note: optional(doc.note, text) });
      }),
    });
  },
  office_details: raw => {
    const block = fields(raw, ['type', 'name', 'address', 'phone', 'email', 'hours', 'website', 'map_url']);
    return present({
      type: 'office_details' as const, name: label(block.name), address: optional(block.address, text),
      phone: optional(block.phone, label), email: optional(block.email, emailAddress), hours: optional(block.hours, text),
      website: optional(block.website, govUrl), map_url: optional(block.map_url, mapUrl),
    });
  },
  download: raw => {
    const block = fields(raw, ['type', 'items']);
    return {
      type: 'download',
      items: list(block.items).map(entry => {
        const file = fields(entry, ['title', 'url', 'file_type', 'description', 'size']);
        return present({ title: label(file.title), url: govUrl(file.url), file_type: optional(file.file_type, label), description: optional(file.description, text), size: optional(file.size, label) });
      }),
    };
  },
  fees: raw => {
    const block = fields(raw, ['type', 'title', 'items', 'processing_time']);
    return present({
      type: 'fees' as const, title: optional(block.title, label),
      items: list(block.items).map(entry => {
        const fee = fields(entry, ['label', 'amount', 'currency', 'note']);
        return present({ label: label(fee.label), amount: label(fee.amount), currency: label(fee.currency), note: optional(fee.note, text) });
      }),
      processing_time: optional(block.processing_time, label),
    });
  },
  clarification: raw => {
    const block = fields(raw, ['type', 'question', 'options']);
    return { type: 'clarification', question: text(block.question), options: list(block.options, 2, 6).map(entry => ({ label: label(fields(entry, ['label']).label) })) };
  },
  notice: raw => {
    const block = fields(raw, ['type', 'level', 'title', 'text']);
    if (block.level !== 'info' && block.level !== 'important' && block.level !== 'warning') fail();
    return present({ type: 'notice' as const, level: block.level as NoticeBlock['level'], title: optional(block.title, label), text: text(block.text) });
  },
  follow_up_questions: raw => {
    const block = fields(raw, ['type', 'items']);
    return { type: 'follow_up_questions', items: list(block.items, 1, 4).map(label) };
  },
  application_draft: raw => {
    const block = fields(raw, ['type', 'draft_id', 'title', 'fields']);
    if (typeof block.draft_id !== 'string' || !DRAFT_ID.test(block.draft_id)) fail();
    return {
      type: 'application_draft', draft_id: block.draft_id as string, title: label(block.title),
      fields: list(block.fields).map(entry => {
        const field = fields(entry, ['name', 'label']);
        if (typeof field.name !== 'string' || !FIELD_NAME.test(field.name)) fail();
        return { name: field.name as string, label: label(field.label) };
      }),
    };
  },
};

const known = (type: unknown): type is BlockType => typeof type === 'string' && Object.hasOwn(validators, type);

// One block, or undefined when it breaks the contract or has an unknown type.
export function readBlock(value: unknown): Block | undefined {
  if (!record(value) || !known(value.type)) return undefined;
  try { return validators[value.type](value); } catch (error) {
    if (error instanceof Invalid) return undefined;
    throw error;
  }
}

// Valid blocks of a list of at most twelve; invalid ones are dropped one by one, a longer list is ignored.
export function readBlocks(value: unknown): Block[] {
  if (!Array.isArray(value) || value.length > MAX_BLOCKS) return [];
  return value.map(readBlock).filter((block): block is Block => block !== undefined);
}

// Blocks from a chat reply; any other version, or blocks without one, falls back to the answer text.
export function readReplyBlocks(reply: unknown): Block[] {
  if (!record(reply) || reply.blocks_version !== BLOCKS_VERSION) return [];
  return readBlocks(reply.blocks);
}

// The backend's verdict for a whole reply: blocks and blocks_version come together and every block is valid.
export function validReplyBlocks(reply: unknown): boolean {
  if (!record(reply)) return false;
  const version = reply.blocks_version ?? undefined, blocks = reply.blocks ?? undefined;
  if (version === undefined && blocks === undefined) return true;
  if (version !== BLOCKS_VERSION || !Array.isArray(blocks) || !blocks.length || blocks.length > MAX_BLOCKS) return false;
  return blocks.every(block => readBlock(block) !== undefined);
}
