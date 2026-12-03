import { validateApiBase } from './apiConfig';
import { readChatStream, STREAM_MEDIA } from './chatStream';

export async function streamingChatRequest(base: string, token: string, body: unknown, signal: AbortSignal, onText: (text: string) => void, transport?: typeof fetch): Promise<Response> {
  const origin = validateApiBase(base);
  const controller = new AbortController();
  const abort = () => controller.abort();
  signal.addEventListener('abort', abort, { once: true });
  if (signal.aborted) controller.abort();
  const timer = setTimeout(abort, 40000);
  try {
    // Expo's installed transport exposes response.body on Android/iOS. No dependency added.
    const request = transport ?? (await import('expo/fetch')).fetch as typeof fetch;
    const response = await request(origin + '/api/chat/message', {
      method: 'POST', credentials: 'omit', redirect: 'error', cache: 'no-store', signal: controller.signal,
      headers: { Authorization: 'Bearer ' + token, 'Content-Type': 'application/json', Accept: STREAM_MEDIA }, body: JSON.stringify(body),
    });
    if (response.ok && response.headers.get('Content-Type')?.startsWith(STREAM_MEDIA)) {
      const reply = await readChatStream(response, onText, controller.signal);
      return new Response(JSON.stringify(reply), { status: response.status, headers: { 'Content-Type': 'application/json' } });
    }
    // A legacy server may return JSON to the same request; never resend automatically.
    const reader = response.body?.getReader();
    if (!reader) throw new Error('Missing response body');
    let text = ''; let bytes = 0;
    const decoder = new TextDecoder('utf-8', { fatal: true });
    try {
      for (;;) {
        const {done,value}=await reader.read(); if(done)break;
        if(controller.signal.aborted || (bytes+=value.byteLength)>65536)throw new Error('Invalid response');
        text+=decoder.decode(value,{stream:true});
      }
      text+=decoder.decode();
    } catch(error) {await reader.cancel().catch(()=>{});throw error}
    finally {reader.releaseLock()}
    if(controller.signal.aborted)throw new Error('Aborted response');
    return new Response(response.status===204 ? null : text,{status:response.status,headers:response.headers});
  } finally { clearTimeout(timer); signal.removeEventListener('abort', abort); }
}
