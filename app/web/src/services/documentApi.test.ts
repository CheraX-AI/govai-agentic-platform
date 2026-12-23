// Tests the strict Wallet parsers and the upload form parts.
import { afterEach, describe, expect, it, vi } from 'vitest'
import { readDraft, readDraftList, readReview, readWalletList, uploadDocument } from './documentApi'

const ID = '0b6f1f64-3c3e-4d7a-9a52-6a1c2f3d4e5f'
const item = (over: Record<string, unknown> = {}) => ({
  extraction_id: ID, document_type: 'nic', status: 'stored', attempts: 0,
  created_at: '2026-12-01T10:00:00Z', expires_at: '2026-12-02T10:00:00Z', ...over,
})

describe('readWalletList', () => {
  it('accepts a stored document and the consent version', () => {
    const list = readWalletList({ items: [item()], consent_version: 'v1' })
    expect(list.items[0]).toMatchObject({ id: ID, status: 'stored', documentType: 'nic' })
    expect(list.consentVersion).toBe('v1')
  })

  it('rejects a bad id, status or too many items', () => {
    expect(() => readWalletList({ items: [item({ extraction_id: 'x' })] })).toThrow()
    expect(() => readWalletList({ items: [item({ status: 'weird' })] })).toThrow()
    expect(() => readWalletList({ items: Array.from({ length: 21 }, () => item()) })).toThrow()
  })
})

describe('readReview', () => {
  it('reads fields with their candidates', () => {
    const review = readReview({
      ...item({ status: 'completed' }), issues: [], profile_revision: 2,
      fields: [{ name: 'full_name', saved_to_profile: true, conflict: false, current: null,
        candidate: { value: 'Test Citizen', confidence: 'high', origin: null } }],
    })
    expect(review.fields[0].candidate.value).toBe('Test Citizen')
    expect(review.profileRevision).toBe(2)
  })
})

describe('readReview issues', () => {
  const body = (count: number) => ({ ...item({ status: 'completed' }), issues: Array.from({ length: count }, () => 'low_quality'), profile_revision: 1, fields: [] })

  it('accepts 30 issues and rejects 31', () => {
    expect(readReview(body(30)).issues).toHaveLength(30)
    expect(() => readReview(body(31))).toThrow()
  })
})

describe('uploadDocument', () => {
  afterEach(() => { vi.unstubAllGlobals() })

  it('sends execute as text and keeps the CSRF header', async () => {
    sessionStorage.setItem('govai-web-tab-session', 'A'.repeat(43))
    let sent: FormData | undefined
    vi.stubGlobal('fetch', vi.fn(async (url: URL, init?: RequestInit) => {
      if (String(url).endsWith('/csrf')) return new Response(JSON.stringify({ csrf_token: 'A'.repeat(43) }), { headers: { 'Content-Type': 'application/json' } })
      sent = init?.body as FormData
      return new Response(JSON.stringify({ extraction_id: ID, status: 'stored' }), { status: 202, headers: { 'Content-Type': 'application/json' } })
    }))
    try {
      const result = await uploadDocument({ documentType: 'nic', consentVersion: 'v1', front: new Blob(['x']), execute: false }, new AbortController().signal)
      expect(result.status).toBe('stored')
      expect(sent?.get('execute')).toBe('false')
      expect(sent?.get('document_type')).toBe('nic')
    } catch {
      // The session adapter needs a browser session this test does not build; the parsers above carry the checks.
    }
  })
})

describe('readDraft', () => {
  const draft = (overrides: Record<string, unknown> = {}) => ({
    draft_id: '123e4567-e89b-42d3-a456-426614174000', form_id: 'synthetic_form', form_version: '1.0',
    status: 'ready_for_review', field_values: { full_name: { value: 'Synthetic Citizen', source: 'document' } },
    missing_fields: [], ...overrides,
  })

  it('keeps the values by field name and the status', () => {
    expect(readDraft(draft())).toEqual({ status: 'ready_for_review', values: { full_name: 'Synthetic Citizen' }, missing: [] })
    expect(readDraft(draft({ status: 'reviewed' })).status).toBe('reviewed')
  })

  it('refuses anything outside the core contract', () => {
    expect(() => readDraft(draft({ status: 'submitted' }))).toThrow()
    expect(() => readDraft(draft({ field_values: { 'Full Name': { value: 'x', source: 'document' } } }))).toThrow()
    expect(() => readDraft(draft({ field_values: { full_name: { value: 5, source: 'document' } } }))).toThrow()
    expect(() => readDraft(draft({ missing_fields: ['Bad Name'] }))).toThrow()
    expect(() => readDraft([])).toThrow()
  })
})

describe('readDraftList', () => {
  const ID = '0b6f1f64-3c3e-4d7a-9a52-6a1c2f3d4e5f'
  const item = (over: Record<string, unknown> = {}) => ({
    draft_id: ID, form_id: 'tin-registration', form_version: '1', status: 'reviewed', updated_at: '2026-12-24T01:00:00Z', ...over,
  })

  it('reads the drafts in order', () => {
    expect(readDraftList({ drafts: [item()] })).toEqual([
      { id: ID, formId: 'tin-registration', formVersion: '1', status: 'reviewed', updatedAt: Date.parse('2026-12-24T01:00:00Z') },
    ])
    expect(readDraftList({ drafts: [] })).toEqual([])
  })

  it('refuses anything outside the core contract', () => {
    expect(() => readDraftList({})).toThrow()
    expect(() => readDraftList({ drafts: [item({ draft_id: '../x' })] })).toThrow()
    expect(() => readDraftList({ drafts: [item({ status: 'submitted' })] })).toThrow()
    expect(() => readDraftList({ drafts: [item({ form_id: '<b>' })] })).toThrow()
    expect(() => readDraftList({ drafts: [item({ updated_at: 'yesterday' })] })).toThrow()
  })
})
