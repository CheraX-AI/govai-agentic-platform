// Tests that every block renders in light and dark themes, links stay safe and actions send.
import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'
import type { Block } from '../../../chat/types'
import { getDraft } from '../../../services/documentApi'
import { BlockList } from './BlockList'

// The draft card loads values from the citizen's own draft; tests use a synthetic one
vi.mock('../../../services/documentApi', () => ({ getDraft: vi.fn() }))
const loadDraft = vi.mocked(getDraft)
loadDraft.mockResolvedValue({ status: 'ready_for_review', values: { full_name: 'Synthetic Citizen' }, missing: [] })
const DRAFT_ID = '123e4567-e89b-42d3-a456-426614174000'

const blocks: Record<Block['type'], Block> = {
  text: { type: 'text', text: 'Plain **bold** text' },
  steps: { type: 'steps', title: 'How to apply', items: [{ title: 'Form', text: 'Fill it.' }, { text: 'Hand it in.' }] },
  document_checklist: { type: 'document_checklist', items: [{ text: 'ID card', required: true }, { text: 'Photo', required: false, note: 'Recent' }] },
  office_details: { type: 'office_details', name: 'Test Office', phone: '+94 11 000 0000', email: 'test@example.gov.lk', website: 'https://www.test.gov.lk/a', map_url: 'https://maps.google.com/?q=x' },
  download: { type: 'download', items: [{ title: 'Form TF-1', url: 'https://forms.test.gov.lk/tf1.pdf', file_type: 'PDF', size: '120 KB' }] },
  fees: { type: 'fees', items: [{ label: 'Normal', amount: '1,500.00', currency: 'LKR' }], processing_time: 'Two weeks' },
  clarification: { type: 'clarification', question: 'Which service?', options: [{ label: 'New' }, { label: 'Renewal' }] },
  notice: { type: 'notice', level: 'warning', text: 'Bring originals.' },
  follow_up_questions: { type: 'follow_up_questions', items: ['What are the fees?'] },
  application_draft: { type: 'application_draft', draft_id: DRAFT_ID, title: 'Synthetic Registration', fields: [{ name: 'full_name', label: 'Full name' }, { name: 'email', label: 'Email' }] },
}

const visible: Record<Block['type'], string | RegExp> = {
  text: 'bold', steps: 'How to apply', document_checklist: 'ID card', office_details: 'Test Office', download: 'Form TF-1',
  fees: 'Normal', clarification: 'Which service?', notice: 'Bring originals.', follow_up_questions: 'What are the fees?',
  application_draft: 'Synthetic Registration',
}

describe('BlockList', () => {
  for (const theme of ['light', 'dark']) {
    it.each(Object.keys(blocks) as Block['type'][])(`renders %s in the ${theme} theme`, type => {
      document.documentElement.dataset.theme = theme
      const { container } = render(<BlockList blocks={[blocks[type]]} />)
      expect(screen.getByText(visible[type])).toBeTruthy()
      expect(container.querySelector('.block')).toBeTruthy()
    })
  }

  it('renders nothing for an unknown type', () => {
    const { container } = render(<BlockList blocks={[{ type: 'video' } as unknown as Block]} />)
    expect(container.querySelector('.block')).toBeNull()
  })

  it('counts checklist progress locally and says it is only for reference', async () => {
    render(<BlockList blocks={[blocks.document_checklist]} />)
    expect(screen.getByText(/for your reference only/)).toBeTruthy()
    expect(screen.getByRole('status').textContent).toBe('0 of 2 ready')
    await userEvent.setup().click(screen.getByRole('checkbox', { name: /ID card/ }))
    expect(screen.getByRole('status').textContent).toBe('1 of 2 ready')
  })

  it('opens validated links in a new tab without opener access', () => {
    render(<BlockList blocks={[blocks.download, blocks.office_details]} />)
    const link = screen.getByRole('link', { name: /Form TF-1/ })
    expect(link.getAttribute('href')).toBe('https://forms.test.gov.lk/tf1.pdf')
    expect(link.getAttribute('target')).toBe('_blank')
    expect(link.getAttribute('rel')).toBe('noopener noreferrer')
    expect(screen.getByText(/PDF · 120 KB/)).toBeTruthy()
    expect(screen.getByRole('link', { name: /View on map/ }).getAttribute('href')).toBe('https://maps.google.com/?q=x')
    expect(screen.getByRole('link', { name: '+94 11 000 0000' }).getAttribute('href')).toBe('tel:+94110000000')
  })

  it('never links an unsafe address', () => {
    render(<BlockList blocks={[{ type: 'download', items: [{ title: 'Bad', url: 'javascript:alert(1)' }] }]} />)
    expect(screen.queryByRole('link')).toBeNull()
    expect(screen.getByText('Bad')).toBeTruthy()
  })

  it('sends a chosen clarification option or follow-up, and disables them while busy', async () => {
    const onAsk = vi.fn()
    const { rerender } = render(<BlockList blocks={[blocks.clarification, blocks.follow_up_questions]} onAsk={onAsk} />)
    const user = userEvent.setup()
    await user.click(screen.getByRole('button', { name: 'Renewal' }))
    await user.click(screen.getByRole('button', { name: 'What are the fees?' }))
    expect(onAsk.mock.calls).toEqual([['Renewal'], ['What are the fees?']])
    rerender(<BlockList blocks={[blocks.clarification]} onAsk={onAsk} busy />)
    expect(screen.getByRole('button', { name: 'New' })).toHaveProperty('disabled', true)
  })

  it('uses the warning style only for warnings', () => {
    render(<BlockList blocks={[{ type: 'notice', level: 'info', text: 'FYI' }, blocks.notice]} />)
    const [info, warning] = screen.getAllByRole('note')
    expect(info.className).not.toContain('warning')
    expect(warning.className).toContain('warning')
    expect(within(warning).getByText('Warning')).toBeTruthy()
  })

  it('loads the draft values by ID and shows its status', async () => {
    render(<BlockList blocks={[blocks.application_draft]} />)
    expect(await screen.findByText('Synthetic Citizen')).toBeTruthy()
    expect(screen.getByText('Ready for your review')).toBeTruthy()
    expect(screen.getByText('Not provided')).toBeTruthy()
    expect(screen.getByText(/Nothing has been submitted/)).toBeTruthy()
    expect(loadDraft).toHaveBeenCalledWith(DRAFT_ID, expect.any(AbortSignal))
  })

  it('says when the draft values cannot be loaded and lets the citizen try again', async () => {
    loadDraft.mockRejectedValueOnce(new Error('down'))
    render(<BlockList blocks={[blocks.application_draft]} />)
    expect((await screen.findByRole('alert')).textContent).toMatch(/could not be loaded/)
    await userEvent.setup().click(screen.getByRole('button', { name: 'Try again' }))
    expect(await screen.findByText('Synthetic Citizen')).toBeTruthy()
  })
})
