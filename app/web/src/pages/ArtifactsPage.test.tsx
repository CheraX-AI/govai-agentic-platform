// Tests the Artifacts page: drafts with their status, opening a draft's details, documents and failures.
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'
import { AuthContext } from '../auth/AuthContext'
import type { AuthContextValue } from '../auth/AuthContext'
import { DocumentError } from '../services/documentApi'
import type { DraftSummary, WalletDocument } from '../services/documentApi'
import { formTitle } from '../documents/labels'
import ArtifactsPage from './ArtifactsPage'
import type { ArtifactsService } from './ArtifactsPage'

const DRAFT = '0b6f1f64-3c3e-4d7a-9a52-6a1c2f3d4e5f'
const DOC = '1b6f1f64-3c3e-4d7a-9a52-6a1c2f3d4e5f'
const draft = (over: Partial<DraftSummary> = {}): DraftSummary => ({
  id: DRAFT, formId: 'tin-registration', formVersion: '1', status: 'reviewed', updatedAt: Date.parse('2026-12-24T01:00:00Z'), ...over,
})
const doc = (over: Partial<WalletDocument> = {}): WalletDocument => ({
  id: DOC, documentType: 'nic', status: 'confirmed', attempts: 1, createdAt: Date.parse('2026-12-24T01:00:00Z'),
  expiresAt: Date.parse('2026-12-25T01:00:00Z'), ...over,
})

function service(over: Partial<ArtifactsService> = {}): ArtifactsService {
  return {
    listDrafts: vi.fn(async () => [draft()]),
    getDraft: vi.fn(async () => ({ status: 'reviewed' as const, values: { full_name: 'Synthetic Citizen' }, missing: ['phone_number'] })),
    listDocuments: vi.fn(async () => ({ items: [doc(), doc({ id: '2b6f1f64-3c3e-4d7a-9a52-6a1c2f3d4e5f', status: 'discarded' })] })),
    ...over,
  }
}

const auth = { state: { status: 'checking' }, login: vi.fn(), retry: vi.fn(async () => undefined), logout: vi.fn() } as unknown as AuthContextValue
const show = (artifacts: ArtifactsService) => render(<AuthContext.Provider value={auth}><ArtifactsPage service={artifacts} /></AuthContext.Provider>)

describe('ArtifactsPage', () => {
  it('lists drafts with their status and the kept documents', async () => {
    show(service())
    expect(await screen.findByRole('heading', { name: 'Tin registration' })).toBeTruthy()
    expect(screen.getByText('Confirmed by you')).toBeTruthy()
    expect(await screen.findByRole('heading', { name: 'National Identity Card (NIC)' })).toBeTruthy()
    expect(screen.getAllByRole('link', { name: 'Open in Wallet' })).toHaveLength(1)
  })

  it('loads a draft only when it is opened', async () => {
    const artifacts = service()
    show(artifacts)
    expect(artifacts.getDraft).not.toHaveBeenCalled()
    await userEvent.click(await screen.findByRole('button', { name: 'View details of Tin registration' }))
    expect(artifacts.getDraft).toHaveBeenCalledWith(DRAFT, expect.anything())
    expect(await screen.findByText('Synthetic Citizen')).toBeTruthy()
    expect(screen.getByText('Still needed: Phone number')).toBeTruthy()
    expect(screen.getByText(/not been submitted to the department/)).toBeTruthy()
  })

  it('shows empty states', async () => {
    show(service({ listDrafts: vi.fn(async () => []), listDocuments: vi.fn(async () => ({ items: [] })) }))
    expect(await screen.findByText(/No applications yet/)).toBeTruthy()
    expect(await screen.findByText(/No documents yet/)).toBeTruthy()
  })

  it('shows a failure with a retry and re-checks a rejected session', async () => {
    const listDrafts = vi.fn().mockRejectedValueOnce(new DocumentError(401, 'session_rejected')).mockResolvedValueOnce([draft({ status: 'incomplete' })])
    show(service({ listDrafts }))
    await userEvent.click(await screen.findByRole('button', { name: 'Try again' }))
    expect(auth.retry).toHaveBeenCalled()
    expect(await screen.findByText('Draft: details missing')).toBeTruthy()
  })

  it('shows no applications while core has no draft routes', async () => {
    show(service({ listDrafts: vi.fn(async () => { throw new DocumentError(404, 'documents_unavailable') }) }))
    expect(await screen.findByText(/No applications yet/)).toBeTruthy()
    expect(await screen.findByRole('heading', { name: 'National Identity Card (NIC)' })).toBeTruthy()
  })

  it('names forms from their IDs', () => {
    expect(formTitle('passport_renewal.v2')).toBe('Passport renewal v2')
  })
})
