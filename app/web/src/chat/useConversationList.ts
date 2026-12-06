// Owns the saved-chat list shared by the Recent page and the sidebar recent chats.
import { useCallback, useEffect, useRef, useState } from 'react'
import { deleteConversation, HistoryError, listConversations } from '../services/conversationApi'
import type { ConversationPage, ConversationSummary } from '../services/conversationApi'
import { strings } from './strings'

export type ConversationListService = {
  list: (signal: AbortSignal, offset: number) => Promise<ConversationPage>
  remove: (id: string, signal: AbortSignal) => Promise<void>
}

const gateway: ConversationListService = {
  list: (signal, offset) => listConversations(signal, offset),
  remove: deleteConversation,
}

export type ListLoad = { status: 'idle' | 'loading' | 'ready' | 'error'; message?: string; kind?: HistoryError['kind'] }

export function useConversationList(service: ConversationListService = gateway, onSessionRejected?: () => void) {
  const [items, setItems] = useState<ConversationSummary[]>([])
  const [nextOffset, setNextOffset] = useState<number>()
  const [load, setLoad] = useState<ListLoad>({ status: 'idle' })
  const [more, setMore] = useState(false)
  const [removing, setRemoving] = useState<string>()
  const [notice, setNotice] = useState('')
  const controller = useRef<AbortController | null>(null)
  // Chats added locally that the server list may not show yet.
  const optimistic = useRef(new Map<string, ConversationSummary>())
  const listed = useRef(items)
  useEffect(() => { listed.current = items }, [items])
  const status = useRef(load.status)
  useEffect(() => { status.current = load.status }, [load.status])
  const rejected = useRef(onSessionRejected)
  useEffect(() => { rejected.current = onSessionRejected }, [onSessionRejected])
  const source = useRef(service)
  useEffect(() => { source.current = service }, [service])

  const failed = useCallback((caught: unknown) => {
    if (caught instanceof HistoryError && caught.kind === 'session') rejected.current?.()
    return caught instanceof Error ? caught.message : 'Chat history is unavailable. Please try again later.'
  }, [])

  const fetchPage = useCallback(async (offset: number) => {
    controller.current?.abort()
    const current = new AbortController()
    controller.current = current
    if (offset === 0) setLoad(previous => previous.status === 'ready' ? previous : { status: 'loading' })
    else setMore(true)
    try {
      const page = await source.current.list(current.signal, offset)
      if (controller.current !== current) return
      for (const item of page.conversations) optimistic.current.delete(item.id)
      setItems(previous => {
        const base = offset === 0 ? [...optimistic.current.values()] : previous
        const known = new Set(base.map(item => item.id))
        return [...base, ...page.conversations.filter(item => !known.has(item.id))]
      })
      setNextOffset(page.nextOffset)
      setLoad({ status: 'ready' })
    } catch (caught) {
      if (controller.current !== current || current.signal.aborted) return
      const message = failed(caught)
      if (offset === 0) setLoad({ status: 'error', message, kind: caught instanceof HistoryError ? caught.kind : 'unavailable' })
      else setNotice(message)
    } finally {
      if (controller.current === current) { controller.current = null; setMore(false) }
    }
  }, [failed])

  useEffect(() => () => controller.current?.abort(), [])

  // Loads the first page once; later calls do nothing until refresh.
  const ensure = useCallback(() => {
    if (status.current === 'idle') { status.current = 'loading'; void fetchPage(0) }
  }, [fetchPage])

  const refresh = useCallback(() => fetchPage(0), [fetchPage])
  const loadMore = useCallback(() => { if (nextOffset !== undefined) void fetchPage(nextOffset) }, [fetchPage, nextOffset])

  // Puts a chat at the top as soon as its first answer arrives, then confirms with the server.
  const insert = useCallback((id: string, question: string, at: number) => {
    const existing = listed.current.find(item => item.id === id)
    const item = {
      id, title: existing?.title ?? (question.trim().slice(0, 200) || 'Untitled chat'),
      createdAt: existing?.createdAt ?? at, lastTurnAt: at,
    }
    if (!existing) optimistic.current.set(id, item)
    setItems(previous => [item, ...previous.filter(entry => entry.id !== id)])
    if (!existing && status.current === 'ready') void fetchPage(0)
  }, [fetchPage])

  const drop = useCallback((id: string) => {
    optimistic.current.delete(id)
    setItems(previous => previous.filter(entry => entry.id !== id))
    setNextOffset(previous => previous === undefined ? undefined : Math.max(0, previous - 1))
  }, [])

  // Takes out a chat the server says is gone, with a quiet notice.
  const forget = useCallback((id: string) => {
    drop(id)
    setNotice(strings.chatGone)
  }, [drop])

  const remove = useCallback(async (item: ConversationSummary) => {
    setRemoving(item.id)
    setNotice('')
    try {
      await source.current.remove(item.id, AbortSignal.timeout(15_000))
      drop(item.id)
      setNotice(strings.deleted(item.title))
      return true
    } catch (caught) {
      // A chat that is already gone is removed all the same.
      if (caught instanceof HistoryError && caught.kind === 'gone') {
        drop(item.id)
        setNotice(strings.chatGone)
        return true
      }
      setNotice(failed(caught))
      return false
    } finally {
      setRemoving(undefined)
    }
  }, [drop, failed])

  // A new user starts with an empty, unloaded list.
  const clear = useCallback(() => {
    controller.current?.abort()
    controller.current = null
    optimistic.current.clear()
    status.current = 'idle'
    setItems([])
    setNextOffset(undefined)
    setLoad({ status: 'idle' })
    setNotice('')
  }, [])

  return { items, nextOffset, load, more, removing, notice, ensure, refresh, loadMore, insert, remove, forget, clear }
}

export type ConversationList = ReturnType<typeof useConversationList>

// Today, Yesterday, Previous 7 days and Older, newest first.
export function groupRecent(items: ConversationSummary[], now = Date.now()) {
  const day = new Date(now)
  day.setHours(0, 0, 0, 0)
  const today = day.getTime(), dayMs = 86_400_000
  const labels = [strings.today, strings.yesterday, strings.previous7, strings.older]
  const groups = labels.map(label => ({ label, items: [] as ConversationSummary[] }))
  for (const item of [...items].sort((a, b) => b.lastTurnAt - a.lastTurnAt)) {
    const index = item.lastTurnAt >= today ? 0 : item.lastTurnAt >= today - dayMs ? 1 : item.lastTurnAt >= today - 7 * dayMs ? 2 : 3
    groups[index].items.push(item)
  }
  return groups.filter(group => group.items.length)
}
