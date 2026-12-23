// Wallet list state: load, poll while documents are read, upload, execute and discard.
import { useCallback, useEffect, useRef, useState } from 'react'
import { discardDocument, DocumentError, executeDocument, listDocuments, uploadDocument } from '../services/documentApi'
import type { DocumentStatus, UploadInput, WalletDocument, WalletList } from '../services/documentApi'

export type WalletService = {
  list: (signal: AbortSignal) => Promise<WalletList>
  upload: (input: UploadInput, signal: AbortSignal) => Promise<{ id: string; status: DocumentStatus }>
  execute: (id: string, signal: AbortSignal) => Promise<void>
  discard: (id: string, signal: AbortSignal) => Promise<void>
}

const gateway: WalletService = { list: listDocuments, upload: uploadDocument, execute: executeDocument, discard: discardDocument }

export type WalletLoad = { status: 'loading' | 'ready' | 'error'; message?: string; unavailable?: boolean }

const POLL_MS = 6000
const POLL_LIMIT_MS = 5 * 60 * 1000
export const isReading = (item: WalletDocument) => item.status === 'pending' || item.status === 'processing'

export function useWallet(service: WalletService = gateway, onSessionRejected?: () => void) {
  const [items, setItems] = useState<WalletDocument[]>([])
  const [consentVersion, setConsentVersion] = useState<string>()
  const [load, setLoad] = useState<WalletLoad>({ status: 'loading' })
  const [notice, setNotice] = useState('')
  const [busy, setBusy] = useState<string>()
  const [slow, setSlow] = useState(false)
  const [tick, setTick] = useState(0)
  const source = useRef(service)
  const rejected = useRef(onSessionRejected)
  const controller = useRef<AbortController | null>(null)
  const since = useRef<number | null>(null)
  const loaded = useRef(false)
  useEffect(() => { source.current = service }, [service])
  useEffect(() => { rejected.current = onSessionRejected }, [onSessionRejected])

  const failed = useCallback((caught: unknown) => {
    if (caught instanceof DocumentError && caught.status === 401) rejected.current?.()
    return caught instanceof Error ? caught.message : 'The Wallet is temporarily unavailable. Please try again.'
  }, [])

  const refresh = useCallback(async () => {
    controller.current?.abort()
    const current = new AbortController()
    controller.current = current
    try {
      const page = await source.current.list(current.signal)
      if (controller.current !== current) return
      setItems(page.items.filter(item => item.status !== 'discarded'))
      setConsentVersion(page.consentVersion)
      setLoad({ status: 'ready' })
      loaded.current = true
    } catch (caught) {
      if (controller.current !== current || current.signal.aborted) return
      const message = failed(caught)
      if (loaded.current) setNotice(message)
      else setLoad({ status: 'error', message, unavailable: caught instanceof DocumentError && caught.code === 'documents_unavailable' })
      if (caught instanceof DocumentError && caught.retryAfterMs) await new Promise(resolve => setTimeout(resolve, caught.retryAfterMs))
    } finally {
      if (controller.current === current) controller.current = null
    }
  }, [failed])

  useEffect(() => {
    void refresh()
    return () => controller.current?.abort()
  }, [refresh])

  const reading = items.some(isReading)
  // Poll while a document is read, only on a visible tab, and stop after five minutes.
  useEffect(() => {
    if (!reading) { since.current = null; return }
    if (slow) return
    since.current ??= Date.now()
    if (document.visibilityState !== 'visible') {
      const resume = () => { if (document.visibilityState === 'visible') setTick(value => value + 1) }
      document.addEventListener('visibilitychange', resume)
      return () => document.removeEventListener('visibilitychange', resume)
    }
    const timer = setTimeout(() => {
      if (since.current !== null && Date.now() - since.current > POLL_LIMIT_MS) { setSlow(true); return }
      void refresh().finally(() => setTick(value => value + 1))
    }, POLL_MS)
    return () => clearTimeout(timer)
  }, [reading, items, slow, tick, refresh])

  const restart = useCallback(() => { since.current = null; setSlow(false) }, [])

  const upload = useCallback(async (input: UploadInput) => {
    setBusy('upload')
    try {
      await source.current.upload(input, new AbortController().signal)
      restart()
      setNotice(input.execute ? 'Uploaded. GovAI is reading your document…' : 'Saved to your Wallet. Press Execute when you want GovAI to read it.')
      await refresh()
    } catch (caught) {
      failed(caught)
      if (caught instanceof DocumentError && caught.code === 'extraction_open') void refresh()
      throw caught
    } finally { setBusy(undefined) }
  }, [failed, refresh, restart])

  const execute = useCallback(async (id: string) => {
    setBusy(id)
    try {
      await source.current.execute(id, new AbortController().signal)
      restart()
      setNotice('Reading your document…')
    } catch (caught) {
      setNotice(failed(caught))
    } finally {
      setBusy(undefined)
      await refresh()
    }
  }, [failed, refresh, restart])

  const discard = useCallback(async (id: string) => {
    setBusy(id)
    try {
      await source.current.discard(id, new AbortController().signal)
      setNotice('Document discarded.')
    } catch (caught) {
      setNotice(failed(caught))
    } finally {
      setBusy(undefined)
      await refresh()
    }
  }, [failed, refresh])

  const refreshNow = useCallback(() => { restart(); void refresh() }, [refresh, restart])

  return { items, consentVersion, load, notice, setNotice, busy, slow, refresh: refreshNow, upload, execute, discard }
}

export type Wallet = ReturnType<typeof useWallet>
