// GA-264 version 1. Intermediate content is plain text only, never trusted blocks.
export const STREAM_MEDIA = 'application/x-ndjson';
export async function readChatStream(response: Response, onText: (text: string) => void, signal: AbortSignal): Promise<unknown> {
  if (!response.body || !response.headers.get('Content-Type')?.toLowerCase().startsWith(STREAM_MEDIA)) throw new Error('Invalid stream');
  const reader = response.body.getReader();
  const decoder = new TextDecoder('utf-8', { fatal: true });
  let buffer = '', text = '', bytes = 0, events = 0;
  let final: Record<string, unknown> | undefined;
  const abort = () => { void reader.cancel().catch(() => {}); };
  signal.addEventListener('abort', abort, { once: true });
  function line(value: string) {
    if (!value || ++events > 2048 || final) throw new Error('Invalid stream order');
    const event = JSON.parse(value);
    if (!event || typeof event !== 'object' || event.v !== 1) throw new Error('Invalid stream version');
    const keys = Object.keys(event).sort((a, b) => a.localeCompare(b)).join(',');
    if (event.type === 'text' && keys === 'text,type,v' && typeof event.text === 'string' && event.text) {
      text += event.text;
      // Reject unpaired UTF-16 surrogates as well as the existing UTF-8 byte bound.
      if (/[\uD800-\uDBFF](?![\uDC00-\uDFFF])|(?<![\uD800-\uDBFF])[\uDC00-\uDFFF]/u.test(text) || new TextEncoder().encode(text).length > 32768) throw new Error('Invalid stream text');
      onText(text);
    } else if (event.type === 'complete' && keys === 'reply,type,v' && event.reply && typeof event.reply === 'object' && !Array.isArray(event.reply)) {
      final = event.reply;
      if (typeof final!.answer !== 'string' || (text && final!.answer !== text) || new TextEncoder().encode(JSON.stringify(final)).length > 65536) throw new Error('Invalid final reply');
    } else throw new Error('Interrupted stream');
  }
  try {
    for (;;) {
      if (signal.aborted) throw new Error('Aborted stream');
      const { done, value } = await reader.read();
      if (signal.aborted) throw new Error('Aborted stream');
      if (done) break;
      bytes += value.byteLength;
      if (bytes > 262144) throw new Error('Stream limit');
      buffer += decoder.decode(value, { stream: true });
      let end: number;
      while ((end = buffer.indexOf('\n')) >= 0) { line(buffer.slice(0, end)); buffer = buffer.slice(end + 1); }
      if (buffer.length > 66560) throw new Error('Frame limit');
    }
    buffer += decoder.decode();
    if (buffer || !final) throw new Error('Incomplete stream');
    return final;
  } catch (error) {
    await reader.cancel().catch(() => {});
    throw error;
  } finally { signal.removeEventListener('abort', abort); reader.releaseLock(); }
}
