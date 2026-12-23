// Tests the chat attachment: resuming the chat after confirm and reusing a stored Wallet document.
import { act, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { DocumentError } from '../../services/documentApi'
import { UPLOAD_DONE_MESSAGE } from '../../documents/labels'
import type { Conversation } from '../../chat/useConversation'
import type { WalletDocument } from '../../services/documentApi'
import type { ReviewService } from '../wallet/DocumentReview'
import { ChatDocumentUpload } from './ChatDocumentUpload'
import type { ChatDocumentService } from './ChatDocumentUpload'

const ID = '0b6f1f64-3c3e-4d7a-9a52-6a1c2f3d4e5f'
const stored: WalletDocument = { id: ID, documentType: 'nic', status: 'completed', attempts: 1, createdAt: 0, expiresAt: 1 }
const review = {
  ...stored, issues: [], profileRevision: 1,
  fields: [{ name: 'full_name', savedToProfile: true, conflict: false, current: null, candidate: { value: 'Test Citizen', confidence: 'high' as const, origin: null } }],
}

function service(item: WalletDocument): ChatDocumentService {
  return {
    list: vi.fn(async () => ({ items: [item], consentVersion: 'v1' })),
    get: vi.fn(async () => ({ ...review, status: item.status })),
    execute: vi.fn(async () => undefined),
    upload: vi.fn(async () => ({ id: ID })),
  }
}

const chat = (count: number) => ({ messages: Array.from({ length: count }, () => ({})), submit: vi.fn(() => true) }) as unknown as Conversation & { submit: ReturnType<typeof vi.fn> }

const reviewer: ReviewService = {
  get: vi.fn(async () => review),
  confirm: vi.fn(async () => ({ profileRevision: 2, savedFields: ['full_name'] })),
  discard: vi.fn(async () => undefined),
}

// jsdom has no modal dialog; the component falls back to the open attribute.
async function confirmReview(conversation: Conversation) {
  const user = userEvent.setup()
  render(<ChatDocumentUpload conversation={conversation} open onClose={vi.fn()} service={service(stored)} review={reviewer} />)
  await user.click(await screen.findByRole('button', { name: 'Review details' }))
  await user.click(await screen.findByRole('button', { name: 'Confirm and save' }))
}

afterEach(() => { vi.useRealTimers() })

describe('ChatDocumentUpload', () => {
  it('offers Continue when the resume message could not be sent', async () => {
    const conversation = chat(2)
    conversation.submit.mockReturnValueOnce(false)
    await confirmReview(conversation)
    await userEvent.click(await screen.findByRole('button', { name: 'Continue' }))
    expect(conversation.submit).toHaveBeenCalledTimes(2)
    expect(conversation.submit).toHaveBeenLastCalledWith(UPLOAD_DONE_MESSAGE)
    expect(await screen.findByText(/Continuing your application/)).toBeTruthy()
  })

  it('tells the app when listing hits a 401', async () => {
    const onSessionRejected = vi.fn()
    const failing = { ...service(stored), list: vi.fn(async () => { throw new DocumentError(401, 'session_rejected') }) }
    render(<ChatDocumentUpload conversation={chat(1)} open onClose={vi.fn()} service={failing} onSessionRejected={onSessionRejected} />)
    await screen.findByText(/session ended/)
    expect(onSessionRejected).toHaveBeenCalled()
  })

  it('stops polling and reports a 401 while reading', async () => {
    vi.useFakeTimers()
    const onSessionRejected = vi.fn()
    const reading = { ...service({ ...stored, status: 'pending' }), get: vi.fn(async () => { throw new DocumentError(401, 'session_rejected') }) }
    render(<ChatDocumentUpload conversation={chat(1)} open onClose={vi.fn()} service={reading} onSessionRejected={onSessionRejected} />)
    await act(async () => { await vi.advanceTimersByTimeAsync(50) })
    await act(async () => { screen.getByRole('button', { name: 'Already being read' }).click() })
    await act(async () => { await vi.advanceTimersByTimeAsync(6100) })
    expect(onSessionRejected).toHaveBeenCalled()
    await act(async () => { await vi.advanceTimersByTimeAsync(12000) })
    expect(reading.get).toHaveBeenCalledTimes(1)
  })

  it('resumes the chat after confirming when it already has messages', async () => {
    const conversation = chat(2)
    await confirmReview(conversation)
    expect(conversation.submit).toHaveBeenCalledWith(UPLOAD_DONE_MESSAGE)
  })

  it('does not send a message in an empty chat', async () => {
    const conversation = chat(0)
    await confirmReview(conversation)
    expect(await screen.findByText('Details saved to your profile.')).toBeTruthy()
    expect(conversation.submit).not.toHaveBeenCalled()
  })

  it('offers the stored Wallet copy of an open NIC', async () => {
    render(<ChatDocumentUpload conversation={chat(1)} open onClose={vi.fn()} service={service({ ...stored, status: 'stored' })} />)
    expect(await screen.findByRole('button', { name: 'Use the copy in your Wallet' })).toBeTruthy()
  })
})
