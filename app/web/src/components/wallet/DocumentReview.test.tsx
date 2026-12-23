// Tests the review form: defaults, Edit, confirm decisions and server errors.
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'
import { DocumentError } from '../../services/documentApi'
import type { DocumentReview as Review } from '../../services/documentApi'
import { DocumentReview } from './DocumentReview'
import type { ReviewService } from './DocumentReview'

const ID = '0b6f1f64-3c3e-4d7a-9a52-6a1c2f3d4e5f'
const field = (name: string, value: string | null, conflict = false) => ({
  name, savedToProfile: true, conflict, current: conflict ? { value: 'Other', source: 'citizen_input' } : null,
  candidate: { value, confidence: 'high' as const, origin: null },
})
const review = (): Review => ({
  id: ID, documentType: 'nic', status: 'completed', attempts: 1, createdAt: 0, expiresAt: 1, issues: [], profileRevision: 4,
  fields: [field('full_name', 'Test Citizen'), field('gender', 'female', true), field('place_of_birth', null)],
})

function service(over: Partial<ReviewService> = {}): ReviewService {
  return {
    get: vi.fn(async () => review()),
    confirm: vi.fn(async () => ({ profileRevision: 5, savedFields: ['full_name'] })),
    discard: vi.fn(async () => undefined),
    ...over,
  }
}

const show = (wallet: ReviewService, onConfirmed = vi.fn()) =>
  render(<DocumentReview id={ID} service={wallet} onConfirmed={onConfirmed} onDiscarded={vi.fn()} onBack={vi.fn()} />)

describe('DocumentReview', () => {
  it('accepts clean values and keeps conflicts and missing ones by default', async () => {
    const wallet = service()
    const onConfirmed = vi.fn()
    show(wallet, onConfirmed)
    await userEvent.click(await screen.findByRole('button', { name: 'Confirm and save' }))
    expect(wallet.confirm).toHaveBeenCalledWith(ID, 4, {
      full_name: { action: 'accept' }, gender: { action: 'keep' }, place_of_birth: { action: 'keep' },
    }, expect.anything())
    expect(onConfirmed).toHaveBeenCalled()
  })

  it('shows an input for Edit and sends its value', async () => {
    const wallet = service()
    show(wallet)
    const user = userEvent.setup()
    const group = (await screen.findByText('Full name')).closest('fieldset') as HTMLElement
    await user.click(group.querySelectorAll('input[type=radio]')[1])
    const input = group.querySelector('input[type=text]') as HTMLInputElement
    await user.clear(input)
    await user.type(input, 'Edited Name')
    await user.click(screen.getByRole('button', { name: 'Confirm and save' }))
    expect(wallet.confirm).toHaveBeenCalledWith(ID, 4, expect.objectContaining({ full_name: { action: 'edit', value: 'Edited Name' } }), expect.anything())
  })

  it('marks fields the server refused', async () => {
    show(service({ confirm: vi.fn(async () => { throw new DocumentError(422, 'field_invalid', ['full_name']) }) }))
    await userEvent.click(await screen.findByRole('button', { name: 'Confirm and save' }))
    expect(await screen.findByText('Check this value.')).toBeTruthy()
  })

  it('tells the app when the session ended', async () => {
    const onSessionRejected = vi.fn()
    render(<DocumentReview id={ID} service={service({ get: vi.fn(async () => { throw new DocumentError(401, 'session_rejected') }) })}
      onConfirmed={vi.fn()} onDiscarded={vi.fn()} onBack={vi.fn()} onSessionRejected={onSessionRejected} />)
    await screen.findByText(/session ended/)
    expect(onSessionRejected).toHaveBeenCalled()
  })

  it('reloads when the profile changed', async () => {
    const wallet = service({ confirm: vi.fn(async () => { throw new DocumentError(409, 'profile_changed') }) })
    show(wallet)
    await userEvent.click(await screen.findByRole('button', { name: 'Confirm and save' }))
    expect(await screen.findByText(/profile changed/)).toBeTruthy()
    expect(wallet.get).toHaveBeenCalledTimes(2)
  })
})
