// Tests the upload form: document choice, photo pick and remove, file type check, consent and submit.
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'
import { DocumentUploadForm } from './DocumentUploadForm'

vi.mock('../../documents/image', () => ({ prepareDocumentImage: vi.fn(async (file: File) => file) }))

const photo = (name = 'front.jpg', type = 'image/jpeg') => new File(['x'], name, { type })

function show(over: Partial<Parameters<typeof DocumentUploadForm>[0]> = {}) {
  const onSubmit = vi.fn(async () => undefined)
  render(<DocumentUploadForm consentVersion="v1" openTypes={[]} submitLabel="Save to Wallet" onSubmit={onSubmit} {...over} />)
  return onSubmit
}

describe('DocumentUploadForm', () => {
  it('asks for the front photo and consent before it can be sent', async () => {
    const onSubmit = show()
    const user = userEvent.setup()
    const send = screen.getByRole('button', { name: 'Save to Wallet' }) as HTMLButtonElement
    expect(send.disabled).toBe(true)
    expect(screen.getByText('Add a photo of the front side to continue.')).toBeTruthy()
    await user.upload(screen.getByLabelText('Front side photo'), photo())
    expect(screen.getByText('front.jpg')).toBeTruthy()
    expect(screen.getByText('Agree to the notice to continue.')).toBeTruthy()
    await user.click(screen.getByRole('checkbox', { name: 'I agree' }))
    await user.click(send)
    expect(onSubmit).toHaveBeenCalledWith({ documentType: 'nic', front: expect.any(File) })
  })

  it('sends the back photo for a NIC and lets a photo be removed', async () => {
    const onSubmit = show()
    const user = userEvent.setup()
    await user.upload(screen.getByLabelText('Front side photo'), photo())
    await user.upload(screen.getByLabelText('Back side photo (optional)'), photo('back.png', 'image/png'))
    await user.click(screen.getByRole('button', { name: 'Remove back side photo' }))
    expect(screen.queryByText('back.png')).toBeNull()
    await user.upload(screen.getByLabelText('Back side photo (optional)'), photo('back.png', 'image/png'))
    await user.click(screen.getByRole('checkbox', { name: 'I agree' }))
    await user.click(screen.getByRole('button', { name: 'Save to Wallet' }))
    expect(onSubmit).toHaveBeenCalledWith({ documentType: 'nic', front: expect.any(File), back: expect.any(File) })
  })

  it('refuses a file that is not a JPEG or PNG photo', async () => {
    show()
    await userEvent.setup({ applyAccept: false }).upload(screen.getByLabelText('Front side photo'), photo('scan.pdf', 'application/pdf'))
    expect(screen.getByRole('alert').textContent).toBe('Use a JPEG or PNG photo.')
    expect(screen.queryByText('scan.pdf')).toBeNull()
  })

  it('shows one photo slot for a birth certificate and marks a document already kept', async () => {
    show({ openTypes: ['nic'] })
    expect((screen.getByRole('radio', { name: /National Identity Card/ }) as HTMLInputElement).disabled).toBe(true)
    expect(screen.getByText('Already in your Wallet')).toBeTruthy()
    expect((screen.getByRole('radio', { name: /Birth certificate/ }) as HTMLInputElement).checked).toBe(true)
    expect(screen.queryByLabelText('Back side photo (optional)')).toBeNull()
  })
})
