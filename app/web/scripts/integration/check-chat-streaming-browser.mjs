import assert from 'node:assert/strict'
import { mkdir, writeFile } from 'node:fs/promises'
import { openBrowser, frontendFixturePatterns, webRoot } from './browserHarness.mjs'
const browser=await openBrowser(),{send,evaluate,go,until}=browser
const folder=webRoot+'node_modules/.tmp/ga264';await mkdir(folder,{recursive:true})
async function choose(value){await evaluate(`(()=>{const s=document.getElementById('preview-result');s.value='${value}';s.dispatchEvent(new Event('change',{bubbles:true}))})()`)}
async function submit(){await evaluate('(()=>{const t=document.getElementById("chat-message");Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype,"value").set.call(t,"Synthetic question");t.dispatchEvent(new Event("input",{bubbles:true}))})()');await evaluate('document.querySelector(".chat-composer").requestSubmit()')}
async function reset(){await evaluate('document.querySelector(".chat-new").click()')}
async function screenshot(name){const result=await send('Page.captureScreenshot',{format:'png'});await writeFile(`${folder}/${name}.png`,Buffer.from(result.data,'base64'))}
try{
 await send('Fetch.enable',{patterns:frontendFixturePatterns})
 await send('Emulation.setDeviceMetricsOverride',{width:1366,height:768,deviceScaleFactor:1,mobile:false})
 await go('/preview/chat?tools=1');await until('Boolean(document.getElementById("preview-result"))','preview')
 await choose('stream');const started=Date.now();await submit()
 await until('Boolean(document.querySelector(".chat-partial"))','first partial')
 const firstVisibleMs=Date.now()-started
 assert.equal(await evaluate('document.querySelectorAll(".chat-message.ai,.template-controls,.chat-partial a[href]").length'),0)
 assert.equal(await evaluate('document.querySelector(".chat-partial").textContent.includes("not yet complete")'),true)
 await screenshot('web-partial')
 await until('document.querySelectorAll(".chat-message.ai").length===1','final response')
 const completeMs=Date.now()-started
 assert.equal(await evaluate('document.querySelectorAll(".chat-partial").length'),0)
 // Citations and sources are never shown to citizens.
 assert.equal(await evaluate('document.querySelectorAll(".chat-message.ai .template-controls").length'),1)
 assert.equal(await evaluate('document.querySelectorAll(".template-inline-citation,.template-sources").length'),0)
 assert.ok(firstVisibleMs<completeMs,'partial before completion')
 await screenshot('web-complete')
 await reset();await choose('interrupted');await submit()
 await until('Boolean(document.querySelector(".chat-error"))','interrupted error')
 assert.equal(await evaluate('document.querySelectorAll(".chat-message.ai").length'),0)
 assert.equal(await evaluate('document.querySelector(".chat-partial").textContent.includes("generation did not finish")'),true)
 assert.equal(await evaluate('document.querySelectorAll(".chat-message.ai .template-controls").length'),0)
 await screenshot('web-interrupted')
 await reset();await choose('stream');await submit();await until('Boolean(document.querySelector(".chat-partial"))','reset pending')
 await reset();await new Promise(resolve=>setTimeout(resolve,1900))
 assert.equal(await evaluate('document.querySelectorAll(".chat-partial,.chat-message").length'),0)
 await send('Emulation.setDeviceMetricsOverride',{width:390,height:600,deviceScaleFactor:1,mobile:false})
 await submit();await until('Boolean(document.querySelector(".chat-partial"))','narrow partial')
 assert.equal(await evaluate('document.documentElement.scrollWidth<=innerWidth'),true)
 await screenshot('web-partial-390')
 assert.equal(browser.exceptions.length,0)
 await writeFile(`${folder}/browser-report.json`,JSON.stringify({synthetic:true,firstVisibleMs,completeMs,scope:'Development callback fixture; not real model/network latency',checks:['partial before final','no early cards/citations/actions','final answer without citations','interrupted incomplete','New chat stale suppression','390px overflow']},null,2))
 console.log(`PASS: browser progressive/incomplete/final states, no citations, reset and narrow layout. Synthetic first visible ${firstVisibleMs}ms; complete ${completeMs}ms. Not live latency.`)
}finally{await browser.close()}
