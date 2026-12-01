import './testTabSession.mjs'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { createRequire } from 'node:module'
import { resolve, dirname, extname } from 'node:path'
import { fileURLToPath } from 'node:url'
import { readChatStream, STREAM_MEDIA } from '../../src/services/chatStream.ts'
import { sendChat, ChatError } from '../../src/services/chatApi.ts'
const root=fileURLToPath(new URL('../../../',import.meta.url))
const require=createRequire(import.meta.url),ts=require('typescript'),cache=new Map()
function load(file){
 if(!extname(file))file+='.ts'
 if(cache.has(file))return cache.get(file).exports
 const module={exports:{}};cache.set(file,module)
 const code=ts.transpileModule(readFileSync(file,'utf8'),{compilerOptions:{module:ts.ModuleKind.CommonJS,target:ts.ScriptTarget.ES2022}}).outputText
 new Function('require','module','exports',code)(name=>{if(!name.startsWith('.'))throw Error('Unexpected native dependency '+name);return load(resolve(dirname(file),name))},module,module.exports)
 return module.exports
}
const native=load(resolve(root,'mobile/services/chatStream.ts'))
const nativeApi=load(resolve(root,'mobile/services/chatApi.ts'))
const id='3f2b8c1e-9a4d-4f6b-8c2e-1d7a5b9e0f34'
const answer='English example € <script>window.attack=1</script> [1]'
const reply={answer,sources:[{number:1,title:'Synthetic evidence',page:2}],conversation_id:id}
const line=value=>JSON.stringify(value)+'\n'
const wire=line({v:1,type:'text',text:answer})+line({v:1,type:'complete',reply})
const signal=()=>new AbortController().signal
function response(value,oneByte=false){const data=new TextEncoder().encode(value);return new Response(new ReadableStream({start(c){if(oneByte)for(const byte of data)c.enqueue(new Uint8Array([byte]));else c.enqueue(data);c.close()}}),{headers:{'Content-Type':STREAM_MEDIA}})}
let cases=0
for(const parse of [readChatStream,native.readChatStream]){
 const progress=[]
 assert.deepEqual(await parse(response(wire,true),s=>progress.push(s),signal()),reply)
 assert.deepEqual(progress,[answer]);cases++
 for(const invalid of [
  '',line({v:1,type:'text',text:'x'}),wire+'{}\n',wire.replace('"v":1','"v":2'),wire.trimEnd(),
  line({v:1,type:'text',text:'x',sources:[]}),line({v:1,type:'text',text:'x'.repeat(32769)}),
  line({v:1,type:'text',text:'\ud800'}),line({v:1,type:'error'}),
  line({v:1,type:'text',text:'different'})+line({v:1,type:'complete',reply}),
  line({v:1,type:'complete',reply})+line({v:1,type:'text',text:'late'}),
  ' '.repeat(262145),line({v:1,type:'complete',reply:{answer:123}}),
 ]){await assert.rejects(parse(response(invalid),()=>{},signal()));cases++}
 const controller=new AbortController()
 await assert.rejects(parse(response(wire),()=>controller.abort(),controller.signal));cases++
 let complete
 const delayed=new Response(new ReadableStream({start(c){c.enqueue(new TextEncoder().encode(line({v:1,type:'text',text:answer})));complete=()=>{c.enqueue(new TextEncoder().encode(line({v:1,type:'complete',reply})));c.close()}}}),{headers:{'Content-Type':STREAM_MEDIA}})
 let received=false,finished=false
 const pending=parse(delayed,()=>{received=true},signal()).then(()=>{finished=true})
 await new Promise(r=>setImmediate(r));assert.equal(received,true);assert.equal(finished,false)
 complete();await pending;cases++
}
// Exercise actual API validation after streaming, not only the frame parser.
const oldFetch=globalThis.fetch
try{
 let calls=0
 globalThis.fetch=async(url,options)=>{
  if(new URL(url).pathname.endsWith('/csrf'))return Response.json({csrf_token:'A'.repeat(43)})
  calls++;assert.equal(options.headers.Accept,STREAM_MEDIA);assert.equal(options.credentials,'include');assert.equal(options.headers['X-CSRF-Token'],'A'.repeat(43));return response(wire,true)
 }
 const progress=[]
 assert.equal((await sendChat('Synthetic question',signal(),undefined,s=>progress.push(s))).answer,answer)
 assert.deepEqual(progress,[answer]);assert.equal(calls,1)
 const nativeProgress=[]
 assert.equal((await nativeApi.sendChat('https://core.example.test','synthetic-token','Synthetic question',signal(),async(url,options)=>{assert.equal(options.headers.Accept,STREAM_MEDIA);assert.equal(options.credentials,'omit');return response(wire,true)},undefined,s=>nativeProgress.push(s))).answer,answer)
 assert.deepEqual(nativeProgress,[answer]);cases+=2
 for(const api of ['web','native'])for(const kind of ['json','bad source','bad presentation','disconnect']){
  const body=kind==='bad source'?{...reply,sources:[{number:1,title:'x',url:'javascript:bad'}]}:kind==='bad presentation'?{...reply,presentation:{version:99}}:reply
  const transport=async(url)=>new URL(url).pathname.endsWith('/csrf')?Response.json({csrf_token:'A'.repeat(43)}):kind==='json'?Response.json(body):response(line({v:1,type:'text',text:answer})+(kind==='disconnect'?'':line({v:1,type:'complete',reply:body})))
  globalThis.fetch=transport
  const run=()=>api==='web'?sendChat('Synthetic question',signal(),undefined,()=>{}):nativeApi.sendChat('https://core.example.test','token','Synthetic question',signal(),transport,undefined,()=>{})
  if(kind==='bad source'||kind==='disconnect')await assert.rejects(run());else{const r=await run();assert.equal(r.answer,answer);assert.equal(r.presentation,undefined)}
  cases++
 }
}finally{globalThis.fetch=oldFetch}
// The real hook guards partial callbacks and never adds incomplete content to successful messages.
function hookHarness(service){
 const slots=[];let cursor=0
 const react={useState(initial){const i=cursor++;if(!(i in slots))slots[i]=typeof initial==='function'?initial():initial;return[slots[i],v=>slots[i]=typeof v==='function'?v(slots[i]):v]},useRef(initial){const i=cursor++;return slots[i]??={current:initial}},useEffect(){cursor++},useCallback(fn){cursor++;return fn}}
 const modules=new Map()
 function loadHookModule(file){if(!extname(file))file+='.ts';if(modules.has(file))return modules.get(file).exports;const m={exports:{}};modules.set(file,m);const code=ts.transpileModule(readFileSync(file,'utf8'),{compilerOptions:{module:ts.ModuleKind.CommonJS,target:ts.ScriptTarget.ES2022}}).outputText;new Function('require','module','exports',code)(n=>n==='react'?react:n.endsWith('/chatApi')?{sendChat:service,ChatError}:loadHookModule(resolve(dirname(file),n)),m,m.exports);return m.exports}
 const hook=loadHookModule(resolve(root,'web/src/chat/useConversation.ts')).useConversation
 return()=>{cursor=0;return hook(service)}
}
const calls=[];const render=hookHarness((text,signal,id,progress)=>new Promise((resolve,reject)=>calls.push({text,signal,id,progress,resolve,reject})))
render().submit('Synthetic question');calls[0].progress(answer)
assert.equal(render().partial,answer);assert.equal(render().messages.length,1)
calls[0].reject(new Error('disconnect'));await new Promise(r=>setImmediate(r))
assert.equal(render().status,'error');assert.equal(render().partial,answer);assert.equal(render().messages.length,1)
render().retry();assert.equal(render().partial,'');calls[1].progress('Retry partial');render().reset();calls[1].progress('Stale partial')
assert.equal(render().partial,'');assert.equal(render().messages.length,0)
calls[1].resolve({answer:'Late answer',sources:[],conversationId:id});await new Promise(r=>setImmediate(r));assert.equal(render().messages.length,0)
console.log(`PASS: ${cases} web/native streaming parser and API cases; early text, split UTF-8, limits, abort, legacy JSON, final sources/fallback and stale hook guards. Synthetic transport; no live latency claim.`)
