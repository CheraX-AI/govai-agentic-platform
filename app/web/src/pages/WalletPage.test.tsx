// Tests the Wallet page: states, Execute, review button, failure text, discard confirmation and polling.
import { act, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { AuthContext } from '../auth/AuthContext'
import type { AuthContextValue } from '../auth/AuthContext'
import type { WalletService } from '../documents/useWallet'
import type { WalletDocument } from '../services/documentApi'
import WalletPage from './WalletPage'

const ID = '0b6f1f64-3c3e-4d7a-9a52-6a1c2f3d4e5f'
const doc = (over: Partial<WalletDocument> = {}): WalletDocument => ({
  id: ID, documentType: 'nic', status: 'stored', attempts: 0, createdAt: Date.parse('2026-12-01T10:00:00Z'),
  expiresAt: Date.parse('2026-12-02T10:00:00Z'), ...over,
})

function service(items: WalletDocument[]): WalletService & { list: ReturnType<typeof vi.fn>; execute: ReturnType<typeof vi.fn>; discard: ReturnType<typeof vi.fn> } {
  return {
    list: vi.fn(async () => ({ items, consentVersion: 'v1' })),
    upload: vi.fn(async () => ({ id: ID, status: 'stored' as const })),
    execute: vi.fn(async () => undefined),
    discard: vi.fn(async () => undefined),
  }
}

const auth = { state: { status: 'checking' }, login: vi.fn(), retry: vi.fn(), logout: vi.fn() } as unknown as AuthContextValue
const show = (wallet: WalletService) => render(<AuthContext.Provider value={auth}><WalletPage service={wallet} /></AuthContext.Provider>)

afterEach(() => { vi.useRealTimers() })

describe('WalletPage', () => {
  it('shows the empty state', async () => {
    show(service([]))
    expect(await screen.findByText('Your Wallet is empty')).toBeTruthy()
  })

  it('runs Execute for a stored document', async () => {
    const wallet = service([doc()])
    show(wallet)
    await userEvent.click(await screen.findByRole('button', { name: 'Execute NIC' }))
    expect(wallet.execute).toHaveBeenCalledWith(ID, expect.anything())
  })

  it('offers review for a completed document and explains a failed one', async () => {
    show(service([doc({ status: 'completed' }), doc({ id: '1b6f1f64-3c3e-4d7a-9a52-6a1c2f3d4e5f', documentType: 'birth_certificate', status: 'failed', failureCode: 'ocr_rejected' })]))
    expect(await screen.findByRole('button', { name: 'Review details of NIC' })).toBeTruthy()
    expect(screen.getByText(/couldn't read this photo/)).toBeTruthy()
  })

  it('asks before discarding', async () => {
    const wallet = service([doc()])
    show(wallet)
    const user = userEvent.setup()
    await user.click(await screen.findByRole('button', { name: 'Discard NIC' }))
    expect(wallet.discard).not.toHaveBeenCalled()
    await user.click(screen.getByRole('button', { name: 'Confirm discard of NIC' }))
    expect(wallet.discard).toHaveBeenCalledWith(ID, expect.anything())
  })

  it('polls again after six seconds while a document is read', async () => {
    vi.useFakeTimers()
    const wallet = service([doc({ status: 'pending' })])
    show(wallet)
    await act(async () => { await vi.advanceTimersByTimeAsync(100) })
    const first = wallet.list.mock.calls.length
    await act(async () => { await vi.advanceTimersByTimeAsync(6100) })
    expect(wallet.list.mock.calls.length).toBeGreaterThan(first)
  })
})
