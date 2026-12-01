import './testTabSession.mjs'
import assert from 'node:assert/strict'
import { createRequire } from 'node:module'
import { readFileSync } from 'node:fs'
import { fileURLToPath } from 'node:url'
import { resolve, dirname, extname } from 'node:path'
import { ChatError, sendChat } from '../../src/services/chatApi.ts'
import { responseCopyText } from '../../src/services/messageTemplates.ts'

const require = createRequire(import.meta.url)
const ts = require('typescript')
const root = fileURLToPath(new URL('../../', import.meta.url))
function hookHarness(service) {
  const slots = []; let cursor = 0
  const react = {
    useState(initial) { const i = cursor++; if (!(i in slots)) slots[i] = typeof initial === 'function' ? initial() : initial; return [slots[i], value => { slots[i] = typeof value === 'function' ? value(slots[i]) : value }] },
    useRef(initial) { const i = cursor++; return slots[i] ??= { current: initial } },
    useCallback(callback) { cursor++; return callback },
    useEffect() { cursor++ },
  }
  const cache = new Map()
  function load(file) {
    if (!extname(file)) file += '.ts'
    if (cache.has(file)) return cache.get(file).exports
    const module = { exports: {} }; cache.set(file, module)
    const code = ts.transpileModule(readFileSync(file, 'utf8'), { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 } }).outputText
    new Function('require', 'module', 'exports', code)(name => name === 'react' ? react : name.endsWith('/chatApi') ? { ChatError, sendChat: service } : load(resolve(dirname(file), name)), module, module.exports)
    return module.exports
  }
  const { useConversation } = load(resolve(root, 'src/chat/useConversation.ts'))
  return () => { cursor = 0; return useConversation(service) }
}
const calls = []
const service = (text, signal, conversationId) => new Promise((resolve, reject) => calls.push({ text, signal, conversationId, resolve, reject }))
const render = hookHarness(service)
const settle = () => new Promise(resolve => setImmediate(resolve))
const id = '3f2b8c1e-9a4d-4f6b-8c2e-1d7a5b9e0f34'
let chat = render()
assert.equal(chat.submit('First question'), true)
assert.equal(chat.submit('Duplicate'), false)
assert.equal(calls.length, 1)
assert.equal(render().status, 'pending')
calls[0].resolve({ answer: 'First answer', sources: [], conversationId: id }); await settle()
chat = render(); assert.equal(chat.status, 'success'); assert.equal(chat.messages.length, 2)
chat.retry(); assert.equal(calls.length, 1, 'successful response cannot be retried')
chat.submit('Second question')
assert.equal(calls[1].conversationId, id)
calls[1].reject(new ChatError(503, 'Synthetic failure')); await settle()
chat = render(); assert.equal(chat.canRetry, true)
chat.retry(); chat.retry()
assert.equal(calls.length, 3, 'rapid retry is single-flight')
assert.equal(render().messages.length, 3, 'retry reuses the existing citizen turn')
calls[2].resolve({ answer: 'Recovered answer', sources: [], conversationId: id }); await settle()
chat = render(); assert.equal(chat.messages.length, 4); assert.equal(chat.canRetry, false)
chat.submit('Empty answer')
calls[3].resolve({ answer: '   ', sources: [] }); await settle()
chat = render(); assert.equal(chat.status, 'empty'); assert.equal(chat.messages.length, 5)
assert.equal(chat.canRetry, true); assert.match(chat.error.message, /No answer/)
assert.equal(chat.submit(''), false)
chat = render(); assert.equal(chat.canRetry, false)
chat.retry(); assert.equal(calls.length, 4, 'invalid draft cannot retain an older retry')
chat.submit('Pending before New chat'); chat = render(); chat.reset()
assert.equal(calls[4].signal.aborted, true)
calls[4].resolve({ answer: 'Late answer', sources: [], conversationId: id }); await settle()
chat = render(); assert.equal(chat.status, 'idle'); assert.equal(chat.messages.length, 0)
chat.submit('New conversation'); assert.equal(calls[5].conversationId, undefined)
calls[5].reject(new ChatError(403, 'Not permitted')); await settle()
chat = render(); assert.equal(chat.canRetry, false)

// Stop before and after progress, repeated Stop, retry and subsequent messages.
chat.submit('Stop this question'); chat = render(); chat.cancel(); chat.cancel()
assert.equal(calls[6].signal.aborted, true); assert.equal(render().status, 'cancelled')
assert.equal(render().canRetry, true); assert.equal(render().messages.at(-1).sender, 'citizen')
calls[6].resolve({answer:'Late final',sources:[],conversationId:id}); await settle()
assert.equal(render().messages.filter(m=>m.sender==='ai').length, 0)
chat = render(); chat.retry(); chat.retry(); assert.equal(calls.length, 8)
chat = render(); chat.cancel(); assert.equal(calls[7].signal.aborted,true)
chat = render(); chat.submit('Next question'); assert.equal(calls.length,9)
calls[8].resolve({answer:'Subsequent answer',sources:[],conversationId:id}); await settle()
chat = render(); assert.equal(chat.status,'success'); assert.equal(chat.canRetry,false)
chat.cancel(); assert.equal(render().status,'success','Stop after completion is a no-op')

const fixture = JSON.parse(readFileSync(new URL('./template-contract.fixture.json', import.meta.url), 'utf8'))
const copied = responseCopyText('Summary', fixture.presentation, fixture.sources)
assert.ok(copied.includes(fixture.presentation.blocks.find(b => b.type === 'procedure').steps[0].detail))
assert.ok(copied.includes('| --- |'))
assert.ok(copied.includes(fixture.sources[0].title))
assert.equal(responseCopyText('Legacy', { version: 99, blocks: [{ html: 'UNTRUSTED' }] }, []), 'Legacy')
const originalFetch = globalThis.fetch
try {
  globalThis.fetch = async url => Response.json(String(url).endsWith('/csrf') ? { csrf_token: 'A'.repeat(43) } : { answer: '  ', sources: [] })
  await assert.rejects(sendChat('Synthetic question', new AbortController().signal), error => error.status === 502 && error.kind === 'empty')
} finally { globalThis.fetch = originalFetch }
console.log('PASS: pending/empty/error/success states, single-flight submit/retry, no duplicate turns, no retry after success, invalid-draft retry clearing, New chat abort/late-reply isolation, conversation IDs and structured copy. Hook-state simulation; browser behavior checked separately.')
