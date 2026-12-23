// Tests the photo preview: no blob URL after close, and revoking on unmount.
import { render, screen, waitFor } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import type { WalletDocument } from '../../services/documentApi'
import { DocumentPreview } from './DocumentPreview'

const doc: WalletDocument = { id: '0b6f1f64-3c3e-4d7a-9a52-6a1c2f3d4e5f', documentType: 'nic', status: 'stored', attempts: 0, createdAt: 0, expiresAt: 1 }

afterEach(() => { vi.unstubAllGlobals() })

describe('DocumentPreview', () => {
  it('makes no URL for a photo that arrives after unmount', async () => {
    const create = vi.fn(() => 'blob:x')
    vi.stubGlobal('URL', Object.assign(URL, { createObjectURL: create, revokeObjectURL: vi.fn() }))
    let release: (blob: Blob) => void = () => undefined
    const service = vi.fn(() => new Promise<Blob>(resolve => { release = resolve }))
    const { unmount } = render(<DocumentPreview document={doc} service={service} />)
    unmount()
    release(new Blob(['x']))
    await new Promise(resolve => setTimeout(resolve, 20))
    expect(create).not.toHaveBeenCalled()
  })

  it('revokes its URLs on unmount', async () => {
    const revoke = vi.fn()
    let count = 0
    vi.stubGlobal('URL', Object.assign(URL, { createObjectURL: vi.fn(() => `blob:${count++}`), revokeObjectURL: revoke }))
    const { unmount } = render(<DocumentPreview document={doc} service={async () => new Blob(['x'])} />)
    await waitFor(() => expect(screen.getByAltText('Front side of your NIC')).toBeTruthy())
    unmount()
    expect(revoke).toHaveBeenCalledTimes(2)
  })
})
