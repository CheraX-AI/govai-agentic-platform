// Wallet document requests through the auth-service documents routes.
import { ownedWebCSRF, WebAuthError, withWebSession } from './browserAuthAdapter.ts'

export type DocumentType = 'nic' | 'birth_certificate'
export type DocumentStatus = 'stored' | 'pending' | 'processing' | 'completed' | 'failed' | 'confirmed' | 'discarded'
export type WalletDocument = {
  id: string; documentType: DocumentType; status: DocumentStatus; attempts: number
  createdAt: number; expiresAt: number; failureCode?: string
}
export type WalletList = { items: WalletDocument[]; consentVersion?: string }
export type ReviewField = {
  name: string; savedToProfile: boolean
  candidate: { value: string | null; confidence: 'high' | 'medium' | 'low'; origin: string | null }
  current: { value: string; source: string } | null
  conflict: boolean
}
export type DocumentReview = WalletDocument & { issues: string[]; profileRevision: number; fields: ReviewField[] }
export type Decision = { action: 'accept' | 'edit' | 'keep'; value?: string }
export type ConfirmResult = { profileRevision: number; savedFields: string[] }
export type DraftStatus = 'incomplete' | 'ready_for_review' | 'reviewed'
export type ApplicationDraft = { status: DraftStatus; values: Record<string, string>; missing: string[] }
export type DraftSummary = { id: string; formId: string; formVersion: string; status: DraftStatus; updatedAt: number }
export type UploadInput = {
  documentType: DocumentType; consentVersion: string; front: Blob; back?: Blob; execute: boolean
}

// The largest photo core accepts by default.
export const MAX_DOCUMENT_IMAGE_BYTES = 5 * 1024 * 1024
const MAX_IMAGE_RESPONSE_BYTES = 6 * 1024 * 1024
const JSON_TIMEOUT_MS = 15_000
const IMAGE_TIMEOUT_MS = 20_000
const UPLOAD_TIMEOUT_MS = 60_000

const messages: Record<string, string> = {
  consent_required: 'Please agree to the notice before uploading.',
  extraction_open: 'You already have this document in your Wallet. Discard it first to add a new one.',
  invalid_document: 'This photo could not be accepted. Use a clear JPEG or PNG photo of the whole document.',
  image_too_large: 'The photo is too large. Use a photo up to 5 MB.',
  upload_busy: 'Uploads are busy. Please try again in a moment.',
  documents_busy: 'Uploads are busy. Please try again in a moment.',
  extraction_not_ready: 'This document changed. The list has been refreshed.',
  profile_changed: 'Your profile changed. The latest details were loaded; please review again.',
  field_invalid: 'Some values are not valid. Check the highlighted fields.',
  nothing_to_save: 'Choose at least one detail to save.',
  not_found: 'This document is no longer in your Wallet.',
  documents_unavailable: 'The Wallet is not available yet.',
  extraction_unavailable: 'The Wallet is not available yet.',
  draft_not_found: 'This application draft is no longer available.',
}

export class DocumentError extends Error {
  status: number
  code: string
  fields: string[]
  retryAfterMs?: number
  constructor(status: number, code: string, fields: string[] = [], retryAfterMs?: number) {
    super(documentMessage(status, code))
    this.status = status
    this.code = code
    this.fields = fields
    this.retryAfterMs = retryAfterMs
  }
}

function documentMessage(status: number, code: string) {
  if (messages[code]) return messages[code]
  if (status === 413) return messages.image_too_large
  if (status === 404) return messages.documents_unavailable
  if (status === 401) return 'Your session ended. Please log in again.'
  if (status === 429) return 'Too many requests. Please wait and try again.'
  return 'The Wallet is temporarily unavailable. Please try again.'
}

const unavailable = () => new DocumentError(503, 'documents_unavailable')
const invalidResponse = () => new DocumentError(502, 'invalid_documents_response')
const record = (value: unknown): value is Record<string, unknown> =>
  typeof value === 'object' && value !== null && !Array.isArray(value)
const NAME = /^[a-z][a-z0-9_]{0,63}$/
const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/
const STATUSES: DocumentStatus[] = ['stored', 'pending', 'processing', 'completed', 'failed', 'confirmed', 'discarded']

export const isDocumentId = (value: unknown): value is string => typeof value === 'string' && UUID.test(value)
const time = (value: unknown) => typeof value === 'string' && value.length <= 40 ? Date.parse(value) : NaN
const text = (value: unknown, max = 300): value is string => typeof value === 'string' && [...value].length <= max
const whole = (value: unknown, max: number): value is number =>
  Number.isInteger(value) && (value as number) >= 0 && (value as number) <= max

// The code and field names of a small JSON error body.
function errorBody(raw: string): { code: string; fields: string[] } {
  if (raw.length > 4096) return { code: '', fields: [] }
  try {
    const body: unknown = JSON.parse(raw)
    if (!record(body)) return { code: '', fields: [] }
    const fields = Array.isArray(body.fields)
      ? body.fields.filter((name): name is string => typeof name === 'string' && NAME.test(name)).slice(0, 20) : []
    return { code: typeof body.code === 'string' && NAME.test(body.code) ? body.code : '', fields }
  } catch { return { code: '', fields: [] } }
}

function retryAfter(response: Response) {
  const value = response.headers.get('Retry-After')
  return value && /^[0-9]{1,4}$/.test(value) ? Number(value) * 1000 : undefined
}

async function request(path: 'documents' | 'documents/upload', body: BodyInit, headers: Record<string, string>,
  signal: AbortSignal, timeoutMs: number): Promise<Response> {
  const base = new URL(import.meta.env?.VITE_AUTH_API_URL ?? 'https://localhost:5001')
  if (base.protocol !== 'https:' || base.username || base.password || base.search ||
      base.hash || base.pathname !== '/') throw unavailable()
  const bounded = AbortSignal.any([signal, AbortSignal.timeout(timeoutMs)])
  const response = await withWebSession(async () => {
    bounded.throwIfAborted()
    let csrf: string
    try { csrf = await ownedWebCSRF() }
    catch (error) { throw error instanceof WebAuthError && error.status === 401 ? new DocumentError(401, 'session_rejected') : unavailable() }
    bounded.throwIfAborted()
    try {
      return await fetch(new URL(`/api/v1/web/${path}`, base), {
        method: 'POST', credentials: 'include', cache: 'no-store', redirect: 'error', signal: bounded,
        headers: { 'X-GovAI-Web': '1', 'X-CSRF-Token': csrf, ...headers }, body,
      })
    } catch {
      if (signal.aborted) signal.throwIfAborted()
      throw unavailable()
    }
  })
  if (response.ok) return response
  const failure = errorBody(await response.text().catch(() => ''))
  throw new DocumentError(response.status, failure.code, failure.fields, retryAfter(response))
}

async function action(payload: Record<string, unknown>, signal: AbortSignal): Promise<Response> {
  return request('documents', JSON.stringify(payload), { 'Content-Type': 'application/json' }, signal, JSON_TIMEOUT_MS)
}

async function readJson(response: Response): Promise<unknown> {
  const raw = await response.text()
  if (raw.length > 512 * 1024) throw invalidResponse()
  try { return JSON.parse(raw) as unknown } catch { throw invalidResponse() }
}

function readDocument(value: unknown): WalletDocument {
  if (!record(value) || !isDocumentId(value.extraction_id) ||
      (value.document_type !== 'nic' && value.document_type !== 'birth_certificate') ||
      !STATUSES.includes(value.status as DocumentStatus) || !whole(value.attempts, 1000)) throw invalidResponse()
  const createdAt = time(value.created_at), expiresAt = time(value.expires_at)
  if (!Number.isFinite(createdAt) || !Number.isFinite(expiresAt)) throw invalidResponse()
  if (value.failure_code != null && (typeof value.failure_code !== 'string' || !NAME.test(value.failure_code))) throw invalidResponse()
  return {
    id: value.extraction_id, documentType: value.document_type, status: value.status as DocumentStatus,
    attempts: value.attempts, createdAt, expiresAt,
    ...(typeof value.failure_code === 'string' ? { failureCode: value.failure_code } : {}),
  }
}

export function readWalletList(value: unknown): WalletList {
  if (!record(value) || !Array.isArray(value.items) || value.items.length > 20) throw invalidResponse()
  if (value.consent_version != null && !text(value.consent_version, 64)) throw invalidResponse()
  return {
    items: value.items.map(readDocument),
    ...(typeof value.consent_version === 'string' && value.consent_version ? { consentVersion: value.consent_version } : {}),
  }
}

function readField(value: unknown): ReviewField {
  if (!record(value) || typeof value.name !== 'string' || !NAME.test(value.name) ||
      typeof value.saved_to_profile !== 'boolean' || typeof value.conflict !== 'boolean' || !record(value.candidate)) throw invalidResponse()
  const { candidate, current } = value
  if ((candidate.value !== null && !text(candidate.value)) ||
      (candidate.confidence !== 'high' && candidate.confidence !== 'medium' && candidate.confidence !== 'low') ||
      (candidate.origin != null && !text(candidate.origin, 64))) throw invalidResponse()
  let known: ReviewField['current'] = null
  if (current != null) {
    if (!record(current) || !text(current.value) || !text(current.source, 64)) throw invalidResponse()
    known = { value: current.value, source: current.source }
  }
  return {
    name: value.name, savedToProfile: value.saved_to_profile, conflict: value.conflict, current: known,
    candidate: { value: candidate.value, confidence: candidate.confidence, origin: typeof candidate.origin === 'string' ? candidate.origin : null },
  }
}

export function readReview(value: unknown): DocumentReview {
  const base = readDocument(value)
  const body = value as Record<string, unknown>
  if (!Array.isArray(body.issues) || body.issues.length > 30 || !body.issues.every(item => text(item, 64)) ||
      !whole(body.profile_revision, Number.MAX_SAFE_INTEGER) || !Array.isArray(body.fields) || body.fields.length > 20) throw invalidResponse()
  return { ...base, issues: body.issues as string[], profileRevision: body.profile_revision, fields: body.fields.map(readField) }
}

function readConfirm(value: unknown): ConfirmResult {
  if (!record(value) || !whole(value.profile_revision, Number.MAX_SAFE_INTEGER) || !Array.isArray(value.saved_fields) ||
      value.saved_fields.length > 20 || !value.saved_fields.every(name => typeof name === 'string' && NAME.test(name))) throw invalidResponse()
  return { profileRevision: value.profile_revision, savedFields: value.saved_fields as string[] }
}

const DRAFT_STATUSES: DraftStatus[] = ['incomplete', 'ready_for_review', 'reviewed']
const MAX_DRAFT_FIELDS = 60

// A draft's values by field name; anything outside the core contract is refused.
export function readDraft(value: unknown): ApplicationDraft {
  if (!record(value) || !DRAFT_STATUSES.includes(value.status as DraftStatus) || !record(value.field_values) ||
      !Array.isArray(value.missing_fields) || value.missing_fields.length > MAX_DRAFT_FIELDS) throw invalidResponse()
  const entries = Object.entries(value.field_values)
  if (entries.length > MAX_DRAFT_FIELDS) throw invalidResponse()
  const values: Record<string, string> = {}
  for (const [name, item] of entries) {
    if (!NAME.test(name) || !record(item) || !text(item.value, 1000) || !text(item.source, 64)) throw invalidResponse()
    values[name] = item.value
  }
  if (!value.missing_fields.every(name => typeof name === 'string' && NAME.test(name))) throw invalidResponse()
  return { status: value.status as DraftStatus, values, missing: value.missing_fields as string[] }
}

const FORM_ID = /^[A-Za-z0-9][A-Za-z0-9_.:-]{0,99}$/
const MAX_DRAFTS = 50

// The citizen's drafts, newest first; core sends no field values in the list.
export function readDraftList(value: unknown): DraftSummary[] {
  if (!record(value) || !Array.isArray(value.drafts) || value.drafts.length > MAX_DRAFTS) throw invalidResponse()
  return value.drafts.map(item => {
    if (!record(item) || !isDocumentId(item.draft_id) || typeof item.form_id !== 'string' || !FORM_ID.test(item.form_id) ||
        !text(item.form_version, 40) || !DRAFT_STATUSES.includes(item.status as DraftStatus)) throw invalidResponse()
    const updatedAt = time(item.updated_at)
    if (!Number.isFinite(updatedAt)) throw invalidResponse()
    return { id: item.draft_id, formId: item.form_id, formVersion: item.form_version, status: item.status as DraftStatus, updatedAt }
  })
}

export async function listDrafts(signal: AbortSignal): Promise<DraftSummary[]> {
  return readDraftList(await readJson(await action({ action: 'drafts' }, signal)))
}

export async function getDraft(id: string, signal: AbortSignal): Promise<ApplicationDraft> {
  if (!isDocumentId(id)) throw new DocumentError(404, 'draft_not_found')
  return readDraft(await readJson(await action({ action: 'draft', draft_id: id }, signal)))
}

export async function listDocuments(signal: AbortSignal): Promise<WalletList> {
  return readWalletList(await readJson(await action({ action: 'list' }, signal)))
}

export async function getDocument(id: string, signal: AbortSignal): Promise<DocumentReview> {
  if (!isDocumentId(id)) throw new DocumentError(404, 'not_found')
  return readReview(await readJson(await action({ action: 'get', extraction_id: id }, signal)))
}

export async function executeDocument(id: string, signal: AbortSignal): Promise<void> {
  if (!isDocumentId(id)) throw new DocumentError(404, 'not_found')
  await action({ action: 'execute', extraction_id: id }, signal)
}

export async function discardDocument(id: string, signal: AbortSignal): Promise<void> {
  if (!isDocumentId(id)) throw new DocumentError(404, 'not_found')
  await action({ action: 'discard', extraction_id: id }, signal)
}

// A value is sent only for an edit.
export async function confirmDocument(id: string, profileRevision: number, decisions: Record<string, Decision>,
  signal: AbortSignal): Promise<ConfirmResult> {
  if (!isDocumentId(id)) throw new DocumentError(404, 'not_found')
  const sent: Record<string, Decision> = {}
  for (const [name, decision] of Object.entries(decisions)) {
    sent[name] = decision.action === 'edit' ? { action: 'edit', value: decision.value ?? '' } : { action: decision.action }
  }
  return readConfirm(await readJson(await action(
    { action: 'confirm', extraction_id: id, profile_revision: profileRevision, decisions: sent }, signal)))
}

export async function getDocumentImage(id: string, side: 'front' | 'back', signal: AbortSignal): Promise<Blob> {
  if (!isDocumentId(id)) throw new DocumentError(404, 'not_found')
  const response = await request('documents', JSON.stringify({ action: 'image', extraction_id: id, side }),
    { 'Content-Type': 'application/json' }, signal, IMAGE_TIMEOUT_MS)
  const blob = await response.blob()
  if (response.headers.get('Content-Type')?.split(';')[0].trim() !== 'image/jpeg' ||
      blob.size < 1 || blob.size > MAX_IMAGE_RESPONSE_BYTES) throw invalidResponse()
  return blob
}

export async function uploadDocument(input: UploadInput, signal: AbortSignal): Promise<{ id: string; status: DocumentStatus }> {
  const form = new FormData()
  form.append('document_type', input.documentType)
  form.append('consent', input.consentVersion)
  form.append('execute', input.execute ? 'true' : 'false')
  form.append('front', input.front, 'front.jpg')
  if (input.back) form.append('back', input.back, 'back.jpg')
  const value = await readJson(await request('documents/upload', form, {}, signal, UPLOAD_TIMEOUT_MS))
  if (!record(value) || !isDocumentId(value.extraction_id) || !STATUSES.includes(value.status as DocumentStatus)) throw invalidResponse()
  return { id: value.extraction_id, status: value.status as DocumentStatus }
}
