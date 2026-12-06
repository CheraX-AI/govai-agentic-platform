// Tests the shared saved-chat list: paging, delete, optimistic insert and error kinds.
import { act, renderHook, waitFor } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import { HistoryError } from '../services/conversationApi'
import type { ConversationSummary } from '../services/conversationApi'
import { groupRecent, useConversationList } from './useConversationList'
import type { ConversationListService } from './useConversationList'

const day = 86_400_000
const chat = (n: number, at = Date.now()): ConversationSummary => ({ id: `00000000-0000-4000-8000-00000000000${n}`, title: `Chat ${n}`, createdAt: at, lastTurnAt: at })

function service(pages: ConversationSummary[][]): ConversationListService & { list: ReturnType<typeof vi.fn>; remove: ReturnType<typeof vi.fn> } {
  return {
    list: vi.fn(async (_signal: AbortSignal, offset: number) => {
      const index = offset / 2
      return { conversations: pages[index] ?? [], ...(index + 1 < pages.length ? { nextOffset: offset + 2 } : {}) }
    }),
    remove: vi.fn(async () => undefined),
  }
}

describe('useConversationList', () => {
  it('loads once, then pages', async () => {
    const stub = service([[chat(1), chat(2)], [chat(3)]])
    const { result } = renderHook(() => useConversationList(stub))
    act(() => { result.current.ensure(); result.current.ensure() })
    await waitFor(() => expect(result.current.load.status).toBe('ready'))
    expect(stub.list).toHaveBeenCalledOnce()
    expect(result.current.nextOffset).toBe(2)
    await act(async () => result.current.loadMore())
    await waitFor(() => expect(result.current.items.map(item => item.title)).toEqual(['Chat 1', 'Chat 2', 'Chat 3']))
    expect(result.current.nextOffset).toBeUndefined()
  })

  it('deletes a chat and reports it', async () => {
    const stub = service([[chat(1), chat(2)]])
    const { result } = renderHook(() => useConversationList(stub))
    act(() => result.current.ensure())
    await waitFor(() => expect(result.current.load.status).toBe('ready'))
    let removed = false
    await act(async () => { removed = await result.current.remove(chat(1)) })
    expect(removed).toBe(true)
    expect(result.current.items.map(item => item.title)).toEqual(['Chat 2'])
    expect(result.current.notice).toContain('Deleted')
  })

  it('keeps a failed delete in the list', async () => {
    const stub = service([[chat(1)]])
    stub.remove.mockRejectedValueOnce(new HistoryError('unavailable', 'Chat history is unavailable.'))
    const { result } = renderHook(() => useConversationList(stub))
    act(() => result.current.ensure())
    await waitFor(() => expect(result.current.load.status).toBe('ready'))
    await act(async () => { await result.current.remove(chat(1)) })
    expect(result.current.items).toHaveLength(1)
    expect(result.current.notice).toBe('Chat history is unavailable.')
  })

  it('removes a chat the server says is gone', async () => {
    const stub = service([[chat(1), chat(2)]])
    stub.remove.mockRejectedValueOnce(new HistoryError('gone', 'This chat is no longer available.'))
    const { result } = renderHook(() => useConversationList(stub))
    act(() => result.current.ensure())
    await waitFor(() => expect(result.current.load.status).toBe('ready'))
    let removed = false
    await act(async () => { removed = await result.current.remove(chat(1)) })
    expect(removed).toBe(true)
    expect(result.current.items.map(item => item.title)).toEqual(['Chat 2'])
    expect(result.current.notice).toBe('This chat is no longer available.')
    act(() => result.current.forget(chat(2).id))
    expect(result.current.items).toEqual([])
    expect(result.current.load.status).toBe('ready')
  })

  it('puts a new chat at the top, then refreshes without losing it', async () => {
    const stub = service([[chat(1)]])
    const { result } = renderHook(() => useConversationList(stub))
    act(() => result.current.ensure())
    await waitFor(() => expect(result.current.load.status).toBe('ready'))
    act(() => result.current.insert(chat(9).id, '  How do I renew a passport?  ', Date.now()))
    expect(result.current.items[0]).toMatchObject({ id: chat(9).id, title: 'How do I renew a passport?' })
    await waitFor(() => expect(stub.list).toHaveBeenCalledTimes(2))
    await waitFor(() => expect(result.current.items.map(item => item.id)).toEqual([chat(9).id, chat(1).id]))
  })

  it('moves a known chat to the top without a refresh', async () => {
    const stub = service([[chat(1, 1000), chat(2, 900)]])
    const { result } = renderHook(() => useConversationList(stub))
    act(() => result.current.ensure())
    await waitFor(() => expect(result.current.load.status).toBe('ready'))
    act(() => result.current.insert(chat(2).id, 'ignored', 5000))
    expect(result.current.items.map(item => item.title)).toEqual(['Chat 2', 'Chat 1'])
    expect(stub.list).toHaveBeenCalledOnce()
  })

  it.each([
    ['missing', 'Chat history is not available on this server yet.'],
    ['unavailable', 'Chat history is unavailable.'],
    ['session', 'Your session ended.'],
  ] as const)('reports a %s error', async (kind, message) => {
    const stub = service([])
    stub.list.mockRejectedValueOnce(new HistoryError(kind, message))
    const rejected = vi.fn()
    const { result } = renderHook(() => useConversationList(stub, rejected))
    act(() => result.current.ensure())
    await waitFor(() => expect(result.current.load.status).toBe('error'))
    expect(result.current.load).toMatchObject({ kind, message })
    expect(rejected).toHaveBeenCalledTimes(kind === 'session' ? 1 : 0)
  })

  it('clears everything for a new user', async () => {
    const stub = service([[chat(1)]])
    const { result } = renderHook(() => useConversationList(stub))
    act(() => result.current.ensure())
    await waitFor(() => expect(result.current.load.status).toBe('ready'))
    act(() => result.current.clear())
    expect(result.current.items).toEqual([])
    expect(result.current.load.status).toBe('idle')
  })
})

describe('groupRecent', () => {
  it('groups into Today, Yesterday, Previous 7 days and Older', () => {
    const now = new Date('2026-12-06T12:00:00').getTime()
    const groups = groupRecent([chat(1, now - 40 * day), chat(2, now), chat(3, now - day), chat(4, now - 3 * day)], now)
    expect(groups.map(group => [group.label, group.items.map(item => item.title)])).toEqual([
      ['Today', ['Chat 2']], ['Yesterday', ['Chat 3']], ['Previous 7 days', ['Chat 4']], ['Older', ['Chat 1']],
    ])
  })
})
