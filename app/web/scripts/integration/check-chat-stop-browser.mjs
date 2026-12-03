import assert from 'node:assert/strict'
import {mkdir,writeFile} from 'node:fs/promises'
import {openBrowser,frontendFixturePatterns,webRoot} from './browserHarness.mjs'
const b=await openBrowser(),{send,evaluate,go,until}=b
const folder=webRoot+'node_modules/.tmp/ga265';await mkdir(folder,{recursive:true})
async function outcome(value){await evaluate(`(()=>{const s=document.getElementById('preview-result');s.value='${value}';s.dispatchEvent(new Event('change',{bubbles:true}))})()`)}
async function draft(text){await evaluate(`(()=>{const t=document.getElementById('chat-message');Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype,'value').set.call(t,${JSON.stringify(text)});t.dispatchEvent(new Event('input',{bubbles:true}))})()`)}
async function submit(){await evaluate('document.querySelector(".chat-composer").requestSubmit()')}
async function stop(){await evaluate('(()=>{const s=document.querySelector(".chat-send");s.click();s.click()})()')}
async function shot(name){const r=await send('Page.captureScreenshot',{format:'png'});await writeFile(`${folder}/${name}.png`,Buffer.from(r.data,'base64'))}
try{
 await send('Fetch.enable',{patterns:frontendFixturePatterns})
 await send('Emulation.setDeviceMetricsOverride',{width:1366,height:768,deviceScaleFactor:1,mobile:false})
 await send('Emulation.setFocusEmulationEnabled',{enabled:true})
 await go('/preview/chat?tools=1');await until('Boolean(document.getElementById("preview-result"))','fixture')
 assert.equal(await evaluate('document.querySelector(".chat-send").getAttribute("aria-label")'),'Send message')
 await outcome('stream');await draft('Stop before first text');await submit()
 assert.equal(await evaluate('document.querySelector(".chat-send").getAttribute("aria-label")'),'Stop response')
 await stop();await until('document.querySelector(".chat-feedback").textContent.includes("Response stopped")','stopped before token')
 await evaluate('new Promise(r=>setTimeout(r,1900))');assert.equal(await evaluate('document.querySelectorAll(".chat-message.ai").length'),0)
 await evaluate('document.querySelector(".chat-error button").click();document.querySelector(".chat-error button")?.click()')
 await until('Boolean(document.querySelector(".chat-partial"))','partial')
 await draft('Draft for next question')
 const ax=await send('Accessibility.getFullAXTree');assert.ok(ax.nodes.some(n=>!n.ignored&&n.role?.value==='button'&&n.name?.value==='Stop response'))
 const rect=await evaluate('(()=>{const r=document.querySelector(".chat-send").getBoundingClientRect();return {w:r.width,h:r.height}})()');assert.ok(rect.w>=44&&rect.h>=44)
 await stop();await until('document.querySelector(".chat-partial").textContent.includes("Stopped")','partial marked stopped')
 assert.equal(await evaluate('document.querySelectorAll(".chat-message.citizen").length'),1,'double Stop must not send a prepared draft')
 assert.equal(await evaluate('document.querySelectorAll(".template-inline-citation,.template-controls").length'),0)
 await shot('stopped-desktop')
 await outcome('success');await submit();await until('document.querySelectorAll(".chat-message.ai").length===1','subsequent question')
 assert.equal(await evaluate('document.querySelectorAll(".chat-message.citizen").length'),2)
 assert.equal(await evaluate('document.querySelector(".chat-send").getAttribute("aria-label")'),'Send message')
 await send('Emulation.setDeviceMetricsOverride',{width:390,height:600,deviceScaleFactor:1,mobile:false})
 await outcome('stream');await draft('Keyboard Stop');await submit();await until('Boolean(document.querySelector(".chat-partial"))','narrow partial')
 await evaluate('document.querySelector(".chat-send").focus()');assert.equal(await evaluate('document.activeElement?.getAttribute("aria-label")'),'Stop response');await send('Input.dispatchKeyEvent',{type:'keyDown',key:'Enter',code:'Enter',windowsVirtualKeyCode:13,text:'\r',unmodifiedText:'\r'});await send('Input.dispatchKeyEvent',{type:'keyUp',key:'Enter',code:'Enter',windowsVirtualKeyCode:13})
 await until('document.querySelector(".chat-feedback").textContent.includes("Response stopped")','keyboard stop')
 assert.equal(await evaluate('document.documentElement.scrollWidth<=innerWidth'),true)
 await shot('stopped-390')
 assert.equal(b.exceptions.length,0)
 console.log('PASS: pending-only Stop, keyboard/accessible name/44px target, before/after text, repeated Stop with next draft, partial integrity, retry/no duplicate citizen turn, subsequent send and 390px layout. Synthetic UI fixture.')
}catch(error){console.log(await evaluate('({active:document.activeElement?.getAttribute("aria-label"),button:document.querySelector(".chat-send")?.getAttribute("aria-label"),feedback:document.querySelector(".chat-feedback")?.textContent})'));throw error}finally{await b.close()}
