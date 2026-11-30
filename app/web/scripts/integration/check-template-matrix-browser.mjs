import assert from 'node:assert/strict'
import { readFile, mkdir, writeFile } from 'node:fs/promises'
import { openBrowser, origin, frontendFixturePatterns } from './browserHarness.mjs'

const matrix=JSON.parse(await readFile(new URL('./template-matrix.fixture.json',import.meta.url),'utf8'))
const b=await openBrowser()
const {send,evaluate,until,go}=b
const errors=[],checks=[]
let current=matrix.cases[0].reply,apiCalls=0
const folder='node_modules/.tmp/ga304'
await mkdir(folder,{recursive:true})
b.socket.addEventListener('message',({data})=>{
  const event=JSON.parse(data)
  if(event.method!=='Fetch.requestPaused'||new URL(event.params.request.url).origin!=='https://localhost:5001')return
  void(async()=>{
    apiCalls++
    const {requestId,request}=event.params
    const pathname=new URL(request.url).pathname
    let status=200,body={}
    if(request.method==='OPTIONS')status=204
    else if(pathname.endsWith('/session'))body={subject:'synthetic-test-owner'}
    else if(pathname.endsWith('/csrf'))body={csrf_token:'A'.repeat(43)}
    else if(pathname.endsWith('/chat'))body=current
    else if(pathname.endsWith('/refresh'))status=204
    else status=404
    await send('Fetch.fulfillRequest',{requestId,responseCode:status,responseHeaders:[{name:'Content-Type',value:'application/json'},{name:'Access-Control-Allow-Origin',value:origin},{name:'Access-Control-Allow-Credentials',value:'true'},{name:'Access-Control-Allow-Headers',value:'X-GovAI-Web, X-CSRF-Token, Content-Type'},{name:'Access-Control-Allow-Methods',value:'GET, POST, OPTIONS'}],body:status===204?'':Buffer.from(JSON.stringify(body)).toString('base64')})
  })().catch(error=>{if(error.message!=='Invalid InterceptionId.')errors.push(error.message)})
})
async function viewport(width,height){await send('Emulation.setDeviceMetricsOverride',{width,height,deviceScaleFactor:1,mobile:false})}
async function screenshot(name){const result=await send('Page.captureScreenshot',{format:'png',captureBeyondViewport:false});await writeFile(`${folder}/${name}.png`,Buffer.from(result.data,'base64'))}
async function choose(index){await evaluate(`(()=>{const s=document.querySelector('select');s.value='${index}';s.dispatchEvent(new Event('change',{bubbles:true}))})()`);await until(`document.querySelector('.template-gallery-count')?.textContent==='${index+1}/8'`,'gallery selection')}
async function submit(){await evaluate('(()=>{const t=document.getElementById("chat-message");Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype,"value").set.call(t,"Synthetic GA-304 question");t.dispatchEvent(new Event("input",{bubbles:true}))})()');await evaluate('document.querySelector(".chat-composer").requestSubmit()')}
async function reset(){await evaluate('document.querySelector(".chat-new").click()');await until('document.querySelectorAll(".chat-message").length===0','reset')}
async function withinViewport(selector){return evaluate(`(()=>{const e=document.querySelector(${JSON.stringify(selector)}),r=e?.getBoundingClientRect();return !!r&&r.left>=-1&&r.right<=innerWidth+1})()`)}
try{
  await send('Fetch.enable',{patterns:[...frontendFixturePatterns,{urlPattern:'https://localhost:5001/*'}]})
  await viewport(1440,900);await go('/preview/templates');await until('Boolean(document.querySelector("select"))','gallery')
  await evaluate('document.fonts.ready')
  for(const [width,height] of [[1440,900],[1024,768],[768,900],[390,600],[320,568]]){
    await viewport(width,height)
    for(let index=0;index<8;index++){
      await choose(index)
      assert.equal(await evaluate('document.documentElement.scrollWidth<=innerWidth'),true,`T${index+1} overflow at ${width}`)
      assert.equal(await evaluate('[...document.querySelectorAll(".template-gallery-conversation button")].every(button=>button.disabled)'),true)
      assert.equal(await evaluate('document.querySelectorAll(".template-gallery-conversation a[href],.template-gallery-conversation iframe").length'),0)
      checks.push(`T${String(index+1).padStart(2,'0')} ${width}x${height}`)
    }
    if(width===1440||width===320)await screenshot(`gallery-t08-${width}`)
  }
  assert.equal(apiCalls,0,'gallery never authenticates or calls the agent')
  await viewport(1366,768);await go('/app/chat');await until('Boolean(document.getElementById("chat-message"))','chat')
  for(const fixture of matrix.cases){
    await reset();current=fixture.reply;await submit()
    if(fixture.id==='empty-renderer-fallback'){
      await until('document.querySelector(".chat-error")?.textContent.includes("No answer was returned")','empty response')
      assert.equal(await evaluate('document.querySelectorAll(".chat-message.ai").length'),0)
    }else{
      await until('document.querySelectorAll(".chat-message.ai").length===1',fixture.id)
      assert.equal(await evaluate('Boolean(document.querySelector(".template-card"))'),fixture.valid)
      assert.equal(await evaluate('window.__ga304Attack||0'),0)
      assert.equal(await evaluate('document.querySelectorAll(".template-bubble script,.template-bubble iframe,.template-bubble img,.template-bubble a[href],.template-bubble [onclick]").length'),0)
      if(!fixture.valid)for(const line of fixture.reply.answer.split('\n').filter(Boolean))assert.equal(await evaluate(`document.querySelector('.template-bubble').textContent.includes(${JSON.stringify(line)})`),true)
    }
    checks.push(fixture.id)
  }
  await reset();current=matrix.cases.find(item=>item.id==='multilingual-long-content').reply;await submit();await until('Boolean(document.querySelector(".template-table-scroll"))','multilingual content')
  await evaluate('document.fonts.ready')
  assert.equal(await evaluate('document.fonts.check(\'15px "GovAI Sinhala"\')&&document.fonts.check(\'15px "GovAI Tamil"\')'),true)
  for(const [width,height] of [[1440,900],[390,600],[320,568]]){
    await viewport(width,height)
    assert.equal(await evaluate('document.documentElement.scrollWidth<=innerWidth'),true,'multilingual page overflow')
    assert.equal(await withinViewport('.template-bubble'),true)
    assert.equal(await evaluate('document.querySelectorAll(".template-table-scroll th[scope=col]").length'),3)
    if(width===320)assert.equal(await evaluate('document.querySelector(".template-table-scroll").scrollWidth>document.querySelector(".template-table-scroll").clientWidth'),true)
    await evaluate('(()=>{const v=document.querySelector(".conversation-scroll"),a=document.querySelector(".chat-message.ai");v.scrollTop+=a.getBoundingClientRect().top-v.getBoundingClientRect().top})()')
    await screenshot(`multilingual-${width}`)
    if(width===320){
      await evaluate('document.querySelector(".chat-send").scrollIntoView({block:"nearest"})')
      assert.equal(await evaluate('(()=>{const r=document.querySelector(".chat-send").getBoundingClientRect();return r.top>=0&&r.bottom<=innerHeight+1})()'),true,'composer remains reachable in short layout')
    }
  }
  await viewport(390,600)
  await evaluate('document.querySelector(".template-inline-citation").click()');await until('Boolean(document.querySelector("dialog[open]"))','evidence dialog')
  const ax=await send('Accessibility.getFullAXTree')
  assert.ok(ax.nodes.some(node=>!node.ignored&&node.role?.value==='dialog'),'dialog exposed to accessibility tree')
  assert.ok(ax.nodes.some(node=>!node.ignored&&node.role?.value==='button'&&node.name?.value==='Close'),'named close button')
  assert.equal(await evaluate('[...document.querySelectorAll(".template-inline-citation")].every(button=>{const r=button.getBoundingClientRect();return r.width>=44&&r.height>=44})'),true,'citation target bounds')
  await evaluate('document.querySelector("dialog[open] button").focus()')
  await send('Input.dispatchKeyEvent',{type:'keyDown',key:'Tab',code:'Tab',windowsVirtualKeyCode:9,modifiers:8})
  await send('Input.dispatchKeyEvent',{type:'keyUp',key:'Tab',code:'Tab',windowsVirtualKeyCode:9,modifiers:8})
  assert.equal(await evaluate('document.querySelector("dialog[open]").contains(document.activeElement)'),true,'reverse tab remains in dialog')
  await screenshot('source-panel-390')
  await send('Input.dispatchKeyEvent',{type:'keyDown',key:'Escape',code:'Escape',windowsVirtualKeyCode:27})
  await send('Input.dispatchKeyEvent',{type:'keyUp',key:'Escape',code:'Escape',windowsVirtualKeyCode:27})
  await until('!document.querySelector("dialog[open]")','escape close')
  await send('Emulation.setEmulatedMedia',{features:[{name:'prefers-reduced-motion',value:'reduce'}]})
  await reset();await submit();await until('document.querySelectorAll(".chat-message.ai").length===1','response after reduced-motion setting')
  // The media query remains inspectable after pending content is removed.
  assert.equal(await evaluate('matchMedia("(prefers-reduced-motion: reduce)").matches'),true)
  assert.equal(await evaluate('(()=>{const marker=document.createElement("span");marker.className="chat-typing-dots";document.querySelector(".chat-feedback").append(marker);const animation=getComputedStyle(marker).animationName;marker.remove();return animation==="none"})()'),true,'typing animation respects reduced motion')
  assert.equal(await evaluate('localStorage.length+sessionStorage.length'),0)
  assert.deepEqual(errors,[]);assert.equal(b.exceptions.length,0)
  const result={scope:'Synthetic browser fixtures; selected accessibility-tree/keyboard checks, not a full accessibility or translation audit.',checks,screenshots:['gallery-t08-1440.png','gallery-t08-320.png','multilingual-1440.png','multilingual-390.png','multilingual-320.png','source-panel-390.png'],pending:['Physical Android rendering and enlarged system fonts','Screen-reader behavior','Human Sinhala/Tamil shaping and translation review','Approved RAG document fixtures','Connected GA-289 action cards and live end-to-end integration']}
  await writeFile(`${folder}/report.json`,JSON.stringify(result,null,2)+'\n')
  console.log(`PASS: ${checks.length} gallery/renderer cases, multilingual reflow, source dialog semantics/reverse-tab, safe fallback and inert actions. Screenshots/report: ${folder}. Selected synthetic checks only.`)
}catch(error){console.error('GA-304 diagnostics:',JSON.stringify({errors,exceptions:b.exceptions}));throw error}finally{b.close()}
