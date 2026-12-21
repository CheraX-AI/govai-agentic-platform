// Tests the runtime wiring end to end with an injected chat service; no network.
import { useEffect } from 'react'
import { act, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { AssistantRuntimeProvider } from '@assistant-ui/react'
import { describe, expect, it, vi } from 'vitest'
import { AssistantComposer } from '../../components/chat/AssistantComposer'
import { AssistantThread } from '../../components/chat/AssistantThread'
import { ChoicePopup } from '../../components/chat/ChoicePopup'
import { ChatError } from '../../services/chatApi'
import type { ChatReply } from '../../services/chatApi'
import type { TurnPage } from '../../services/conversationApi'
import type { ChatService } from '../types'
import { useConversation } from '../useConversation'
import type { Conversation } from '../useConversation'
import { useGovRuntime } from './runtime'

type Call = { message: string; conversationId?: string; messageId?: string; settle: (reply: ChatReply | Error) => void }

// A service whose replies the test settles by hand.
function stubService() {
  const calls: Call[] = []
  const service: ChatService = (message, signal, conversationId, messageId) => new Promise((resolve, reject) => {
    signal.addEventListener('abort', () => reject(new DOMException('aborted', 'AbortError')), { once: true })
    calls.push({ message, conversationId, messageId, settle: reply => reply instanceof Error ? reject(reply) : resolve(reply) })
  })
  return { calls, service }
}

let current: Conversation
function Harness({ service, onRejected, loadTurns }: {
  service: ChatService
  onRejected?: () => void
  loadTurns?: (id: string, signal: AbortSignal, before?: number) => Promise<TurnPage>
}) {
  const conversation = useConversation(service, onRejected, { loadTurns })
  useEffect(() => { current = conversation })
  const runtime = useGovRuntime(conversation)
  return (
    <AssistantRuntimeProvider runtime={runtime}>
      <AssistantThread conversation={conversation} />
      <ChoicePopup />
      <AssistantComposer conversation={conversation} />
    </AssistantRuntimeProvider>
  )
}

async function ask(text: string) {
  const user = userEvent.setup()
  await user.type(screen.getByLabelText('Your message'), text)
  await user.click(screen.getByRole('button', { name: 'Send message' }))
}

const reply = (answer: string, extra: Partial<ChatReply> = {}): ChatReply => ({ answer, sources: [], ...extra })

describe('useGovRuntime', () => {
  it('sends, shows pending, then the reply', async () => {
    const { calls, service } = stubService()
    render(<Harness service={service} />)
    await ask('How do I renew?')
    expect(calls).toHaveLength(1)
    expect(calls[0].message).toBe('How do I renew?')
    expect(await screen.findByRole('button', { name: 'Stop response' })).toBeTruthy()
    expect(screen.getByLabelText('Your message')).toHaveProperty('value', '')
    await act(async () => calls[0].settle(reply('Bring your **ID**.')))
    const answer = await screen.findByRole('article', { name: 'GovAI reply message' })
    expect(within(answer).getByText('ID').tagName).toBe('STRONG')
    expect(screen.getByRole('button', { name: 'Send message' })).toBeTruthy()
    expect(screen.getByRole('button', { name: 'Copy response' })).toBeTruthy()
  })

  it('renders validated blocks instead of the answer text and sends a chosen option', async () => {
    const { calls, service } = stubService()
    render(<Harness service={service} />)
    await ask('Passport')
    await act(async () => calls[0].settle(reply('Fallback text', {
      blocks: [{ type: 'clarification', question: 'Which service?', options: [{ label: 'New passport' }, { label: 'Renewal' }] }],
    })))
    // The question stays in the reply and its options show above the message box
    const answer = await screen.findByRole('article', { name: 'GovAI reply message' })
    expect(within(answer).getByText('Which service?')).toBeTruthy()
    expect(within(answer).queryByRole('button', { name: 'Renewal' })).toBeNull()
    expect(screen.queryByText('Fallback text')).toBeNull()
    await userEvent.setup().click(within(screen.getByRole('group', { name: 'Suggested replies' })).getByRole('button', { name: 'Renewal' }))
    await waitFor(() => expect(calls).toHaveLength(2))
    expect(calls[1].message).toBe('Renewal')
    expect(calls[1].conversationId).toBe(calls[0].conversationId)
    expect(screen.getByRole('button', { name: 'New passport' })).toHaveProperty('disabled', true)
  })

  it('stops a pending reply and ignores it when it arrives late', async () => {
    const { calls, service } = stubService()
    render(<Harness service={service} />)
    await ask('Question')
    await userEvent.setup().click(await screen.findByRole('button', { name: 'Stop response' }))
    expect(await screen.findByText(/Response stopped/)).toBeTruthy()
    await act(async () => calls[0].settle(reply('Too late')))
    expect(screen.queryByText('Too late')).toBeNull()
  })

  it('retries a failed question with the same message ID', async () => {
    const { calls, service } = stubService()
    render(<Harness service={service} />)
    await ask('Question')
    await act(async () => calls[0].settle(new ChatError(503, 'Chat is temporarily unavailable.')))
    await userEvent.setup().click(await screen.findByRole('button', { name: 'Retry failed response' }))
    expect(calls).toHaveLength(2)
    expect(calls[1].messageId).toBe(calls[0].messageId)
    expect(screen.getAllByRole('article', { name: 'You message' })).toHaveLength(1)
  })

  it('reports a rejected session', async () => {
    const { calls, service } = stubService()
    const rejected = vi.fn()
    render(<Harness service={service} onRejected={rejected} />)
    await ask('Question')
    await act(async () => calls[0].settle(new ChatError(401, 'Your session ended. Please log in again.')))
    expect(rejected).toHaveBeenCalledOnce()
    expect(screen.queryByRole('button', { name: 'Retry failed response' })).toBeNull()
  })

  it('blocks a second question while one is pending and keeps its text', async () => {
    const { calls, service } = stubService()
    render(<Harness service={service} />)
    await ask('First')
    await act(async () => { expect(current.submit('Second')).toBe(false) })
    const user = userEvent.setup()
    await user.type(screen.getByLabelText('Your message'), 'Draft{Enter}')
    expect(calls).toHaveLength(1)
    expect(screen.getByLabelText('Your message')).toHaveProperty('value', 'Draft')
  })

  it('refuses an over-long question and puts it back in the box', async () => {
    const { calls, service } = stubService()
    render(<Harness service={service} />)
    const long = 'a'.repeat(1001)
    const box = screen.getByLabelText('Your message')
    await act(async () => { (box as HTMLTextAreaElement).focus() })
    await userEvent.setup().paste(long)
    await userEvent.setup().click(screen.getByRole('button', { name: 'Send message' }))
    expect(calls).toHaveLength(0)
    expect(await screen.findByText(/at most 1,000 characters/)).toBeTruthy()
    expect(box).toHaveProperty('value', long)
  })

  it('starts a new conversation ID after a new chat and clears the box', async () => {
    const { calls, service } = stubService()
    render(<Harness service={service} />)
    await ask('First')
    await act(async () => calls[0].settle(reply('One')))
    await userEvent.setup().type(screen.getByLabelText('Your message'), 'unsent')
    await act(async () => current.reset())
    expect(screen.getByLabelText('Your message')).toHaveProperty('value', '')
    expect(screen.queryByRole('article')).toBeNull()
    await ask('Second')
    expect(calls[1].conversationId).toBeDefined()
    expect(calls[1].conversationId).not.toBe(calls[0].conversationId)
  })

  it('opens a saved chat with blocks and loads earlier turns', async () => {
    const { service } = stubService()
    const at = Date.parse('2026-12-01T10:00:00Z')
    const loadTurns = vi.fn(async (_id: string, _signal: AbortSignal, before?: number): Promise<TurnPage> => before === undefined
      ? { turns: [{ seq: 5, question: 'Later question', answer: 'Later answer', createdAt: at, blocks: [{ type: 'notice', level: 'warning', text: 'Bring originals.' }] }], nextBefore: 5 }
      : { turns: [{ seq: 4, question: 'Earlier question', answer: 'Earlier answer', createdAt: at - 1000 }] })
    render(<Harness service={service} loadTurns={loadTurns} />)
    await act(async () => current.open('3f2b8c1e-9a4d-4f6b-8c2e-1d7a5b9e0f34'))
    expect(await screen.findByRole('note', { name: 'Warning' })).toBeTruthy()
    await userEvent.setup().click(await screen.findByRole('button', { name: 'Load earlier messages' }))
    expect(await screen.findByText('Earlier answer')).toBeTruthy()
    expect(loadTurns).toHaveBeenLastCalledWith('3f2b8c1e-9a4d-4f6b-8c2e-1d7a5b9e0f34', expect.anything(), 5)
    const questions = screen.getAllByRole('article', { name: 'You message' }).map(node => node.textContent)
    expect(questions.join(' ')).toMatch(/Earlier question.*Later question/)
  })

  it('shows streamed text as an incomplete reply', async () => {
    const calls: ((text: string) => void)[] = []
    const service: ChatService = (_m, signal, _c, _id, onText) => new Promise((_resolve, reject) => {
      if (onText) calls.push(onText)
      signal.addEventListener('abort', () => reject(new DOMException('aborted', 'AbortError')), { once: true })
    })
    render(<Harness service={service} />)
    await ask('Stream')
    await act(async () => calls[0]('Partial words'))
    const partial = await screen.findByRole('region', { name: 'Incomplete GovAI response' })
    expect(partial.textContent).toContain('not yet complete')
    expect(screen.queryByRole('article', { name: 'GovAI reply message' })).toBeNull()
  })
})
