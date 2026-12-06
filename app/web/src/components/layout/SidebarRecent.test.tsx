// Tests the sidebar recent chats: full-history link, arrow toggle, states, highlight and opening a chat.
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'
import { SidebarRecent } from './SidebarRecent'
import type { RecentChats } from './SidebarRecent'

const items = [
  { id: '00000000-0000-4000-8000-000000000001', title: 'Passport renewal' },
  { id: '00000000-0000-4000-8000-000000000002', title: 'Birth certificate' },
]

function recent(overrides: Partial<RecentChats> = {}): RecentChats {
  return { items, state: 'ready', activeId: items[0].id, load: vi.fn(), open: vi.fn(), ...overrides }
}

describe('SidebarRecent', () => {
  it('links the label to the full history page and starts collapsed', () => {
    render(<SidebarRecent active={false} recent={recent()} />)
    expect(screen.getByRole('link', { name: 'Recent chats' }).getAttribute('href')).toBe('/app/recent')
    expect(screen.getByRole('button', { name: 'Show recent chats' }).getAttribute('aria-expanded')).toBe('false')
    expect(screen.queryByText('Passport renewal')).toBeNull()
  })

  it('expands the list, loads it, highlights the open chat and opens another', async () => {
    const value = recent()
    render(<SidebarRecent active={false} recent={value} />)
    const user = userEvent.setup()
    await user.click(screen.getByRole('button', { name: 'Show recent chats' }))
    expect(value.load).toHaveBeenCalled()
    expect(screen.getByRole('button', { name: 'Hide recent chats' }).getAttribute('aria-expanded')).toBe('true')
    expect(screen.getByRole('link', { name: 'Passport renewal' }).getAttribute('aria-current')).toBe('page')
    await user.click(screen.getByRole('link', { name: 'Birth certificate' }))
    expect(value.open).toHaveBeenCalledWith(items[1].id)
  })

  it('shows loading, missing, error and empty states', async () => {
    const user = userEvent.setup()
    for (const [state, text] of [['loading', 'Loading chats…'], ['missing', 'History is not available yet.'], ['error', 'Chats could not be loaded.']] as const) {
      const { unmount } = render(<SidebarRecent active={false} recent={recent({ state })} />)
      await user.click(screen.getByRole('button', { name: 'Show recent chats' }))
      expect(screen.getByText(text)).toBeTruthy()
      unmount()
    }
    render(<SidebarRecent active={false} recent={recent({ items: [] })} />)
    await user.click(screen.getByRole('button', { name: 'Show recent chats' }))
    expect(screen.getByText('No chats yet.')).toBeTruthy()
  })
})
