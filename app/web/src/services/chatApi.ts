// A document cited in the answer: number matches the [n] marker in the answer text.
// page and url are optional (the documents have no public address yet).
export type ChatSource = { number: number; title: string; page?: number; url?: string }
// conversationId is the backend's ID for the open chat. It is never shown in the UI.
export type ChatReply = { answer: string; sources: ChatSource[]; conversationId?: string }
// code is the backend's error code when it sent one (e.g. answer_pending), or unconfirmed for a lost reply; retryAfterMs is its Retry-After.
export class ChatError extends Error {
 status: number
 code?: string
 retryAfterMs?: number
 constructor(status: number, message: string, code?: string, retryAfterMs?: number) { super(message); this.status = status; this.code = code; this.retryAfterMs = retryAfterMs }
}
// Retry-After in whole seconds, as the gateways send it; anything else is ignored
export function retryAfterMs(value: string | null): number | undefined { const text = value?.trim() ?? ''; return /^\d{1,4}$/.test(text) ? Number(text) * 1000 : undefined }
// The longest question every service accepts (backend/pkg/chatcontract MaxMessageRunes).
export const MAX_MESSAGE_CHARS = 1000
// The backend's conversation ID format: a lowercase UUID (backend/pkg/chatcontract).
const CONVERSATION_ID = /^[0-9a-f]{8}-[0-9a-f]{4}-[1-8][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/
export function isConversationId(value: unknown): value is string { return typeof value === 'string' && CONVERSATION_ID.test(value) }
// The app chooses the conversation ID and a message ID per question; a retry resends both,
// so the backend answers each question once. Without them the backend creates the conversation.
export async function sendChat(message: string, signal: AbortSignal, conversationId?: string, messageId?: string): Promise<ChatReply> {
 const text = message.trim()
 if ((conversationId !== undefined && !isConversationId(conversationId)) || (messageId !== undefined && !isConversationId(messageId))) throw new ChatError(400, 'Unable to continue this conversation. Start a new chat.')
 const payload = {message:text, ...(conversationId ? {conversation_id:conversationId} : {}), ...(messageId ? {message_id:messageId} : {})}
 if (!text || [...text].length > MAX_MESSAGE_CHARS || new TextEncoder().encode(JSON.stringify(payload)).length > 16384) throw new ChatError(400, `Enter a question of at most ${MAX_MESSAGE_CHARS} characters.`)
 const base = new URL(import.meta.env?.VITE_AUTH_API_URL ?? 'https://localhost:5001')
 if(base.protocol !== 'https:' || base.username || base.password || base.search || base.hash || base.pathname !== '/') throw new ChatError(503,'Chat configuration is unavailable.')
 const bounded = AbortSignal.any([signal, AbortSignal.timeout(40_000)])
 async function request(path: string, options: RequestInit) {
  try { return await fetch(new URL('/api/v1/web/'+path,base),{...options,credentials:'include',cache:'no-store',redirect:'error',signal:bounded}) }
  catch { throw new ChatError(503,'Unable to confirm the chat response. Please try again later.','unconfirmed') }
 }
 const headers = {'X-GovAI-Web':'1'}
 const csrfResponse = await request('csrf',{headers})
 if(csrfResponse.status===401) throw new ChatError(401,'Your session ended. Please log in again.')
 if(!csrfResponse.ok) throw new ChatError(503,'Chat is temporarily unavailable.')
 const csrf = await csrfResponse.json().catch(()=>null)
 if(typeof csrf?.csrf_token !== 'string' || !/^[A-Za-z0-9_-]{43}$/.test(csrf.csrf_token)) throw new ChatError(503,'Unable to confirm your session.')
 const response = await request('chat',{method:'POST',headers:{...headers,'Content-Type':'application/json','X-CSRF-Token':csrf.csrf_token},body:JSON.stringify(payload)})
 if(!response.ok) {
  const status=response.status
  const code=(await response.json().catch(()=>null))?.code
  if(status===503&&code==='answer_pending') throw new ChatError(503,'Your question is still being answered.','answer_pending',retryAfterMs(response.headers.get('Retry-After')))
  throw new ChatError(status,status===401?'Your session ended. Please log in again.':status===403?'This chat request was not permitted.':status===400||status===413?'Check your question length and format.':status===429?'Too many requests. Please wait.':status===504?'The chat request timed out. Please try again later.':'Chat is temporarily unavailable. Please try again later.')
 }
 const reply = await response.json().catch(()=>null)
 if(typeof reply?.answer !== 'string' || !reply.answer.trim() || new TextEncoder().encode(reply.answer).length > 32768 || !Array.isArray(reply.sources) || reply.sources.length > 20) throw new ChatError(502,'Unable to retrieve a valid answer.')
 const numbers = new Set<number>()
 const sources: ChatSource[] = []
 for(const source of reply.sources) {
  const invalid = () => new ChatError(502,'Unable to retrieve valid sources.')
  if(!source || typeof source !== 'object' || !Number.isInteger(source.number) || source.number<1 || source.number>100 || numbers.has(source.number)) throw invalid()
  if(typeof source.title !== 'string' || !source.title.trim() || source.title.length>512) throw invalid()
  if(source.page !== undefined && (!Number.isInteger(source.page) || source.page<1 || source.page>100000)) throw invalid()
  if(source.url !== undefined) {
   if(typeof source.url !== 'string' || source.url.length>2048 || /[\s]/.test(source.url)) throw invalid()
   let url: URL
   try {url=new URL(source.url)} catch {throw invalid()}
   if(url.protocol!=='https:'||url.username||url.password) throw invalid()
  }
  numbers.add(source.number)
  sources.push({number:source.number,title:source.title,...(source.page!==undefined?{page:source.page}:{}),...(source.url!==undefined?{url:source.url}:{})})
 }
 // The backend owns the ID: it must be well formed, and a continued chat must keep its ID.
 const returned = reply.conversation_id
 if((returned !== undefined && !isConversationId(returned)) || (conversationId && returned !== conversationId)) throw new ChatError(502,'Unable to retrieve a valid answer.')
 return {answer:reply.answer,sources,...(returned !== undefined ? {conversationId:returned} : {})}
}
