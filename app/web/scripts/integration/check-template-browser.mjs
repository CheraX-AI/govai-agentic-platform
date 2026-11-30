import assert from 'node:assert/strict'
import { readFile, mkdir, writeFile } from 'node:fs/promises'
import { openBrowser, origin, frontendFixturePatterns } from './browserHarness.mjs'

const fixture = JSON.parse(await readFile(new URL('./template-contract.fixture.json', import.meta.url), 'utf8'))
fixture.presentation.blocks[0].markdown = '# Sample guidance\n**Synthetic only.** <script>window.__templateAttack=1</script>\n<img src=x onerror=window.__templateAttack=1>\n[Unsafe](javascript:window.__templateAttack=1) [1]\nඅවශ්‍ය ලේඛන\nதேவையான ஆவணங்கள்'
fixture.sources.push({ number: 2, title: 'Second synthetic source <img src=x onerror=window.__templateAttack=1>', url: 'https://sources.example.test/document' })
fixture.presentation.blocks[0].markdown += '\n**Bold claim [2]**. Missing reference [99]. Noncanonical [01].'
fixture.presentation.blocks.find(block => block.type === 'notice').text += ' Notice evidence [2].'
const b = await openBrowser()
const { send, evaluate, until, go } = b
let replies = 0, apiCalls = 0
const errors = []
b.socket.addEventListener('message', ({ data }) => {
  const event = JSON.parse(data)
  if (event.method !== 'Fetch.requestPaused' || new URL(event.params.request.url).origin !== 'https://localhost:5001') return
  void (async () => {
    apiCalls++
    const { requestId, request } = event.params
    const path = new URL(request.url).pathname
    const headers = Object.fromEntries(Object.entries(request.headers).map(([key, value]) => [key.toLowerCase(), value]))
    const responseHeaders = [{ name: 'Access-Control-Allow-Origin', value: origin }, { name: 'Access-Control-Allow-Credentials', value: 'true' }, { name: 'Access-Control-Allow-Headers', value: 'X-GovAI-Web, X-CSRF-Token, Content-Type' }, { name: 'Access-Control-Allow-Methods', value: 'GET, POST, OPTIONS' }, { name: 'Content-Type', value: 'application/json' }]
    let status = 200, body = {}
    if (request.method === 'OPTIONS') status = 204
    else {
      assert.equal(headers['x-govai-web'], '1')
      if (path.endsWith('/session')) body = { subject: 'synthetic-owner' }
      else if (path.endsWith('/csrf')) body = { csrf_token: 'A'.repeat(43) }
      else if (path.endsWith('/chat')) {
        assert.equal(headers['x-csrf-token'], 'A'.repeat(43))
        replies++
        body = replies === 1 ? fixture : { answer: 'Legacy fallback survives [1].', sources: [{ number: 1, title: 'Other message document', page: 8 }], presentation: { version: 99, blocks: [{ type: 'office', html: '<script>window.__templateAttack=1</script>' }] } }
      } else if (path.endsWith('/refresh')) status = 204
      else status = 404
    }
    await send('Fetch.fulfillRequest', { requestId, responseCode: status, responseHeaders, body: status === 204 ? '' : Buffer.from(JSON.stringify(body)).toString('base64') })
  })().catch(error => { if (error.message !== 'Invalid InterceptionId.') errors.push(error.message) })
})
async function choose(index) {
  await evaluate(`(()=>{const s=document.querySelector('select');s.value='${index}';s.dispatchEvent(new Event('change',{bubbles:true}))})()`)
  await until(`document.querySelector('.template-gallery-count')?.textContent === '${index + 1}/8'`, 'template selected')
}
try {
  await send('Fetch.enable', { patterns: [...frontendFixturePatterns, { urlPattern: 'https://localhost:5001/*' }] })
  await send('Emulation.setDeviceMetricsOverride', { width: 1440, height: 1100, deviceScaleFactor: 1, mobile: false })
  await go('/preview/templates')
  await until('Boolean(document.querySelector("select"))', 'gallery')
  await evaluate('document.fonts.ready')
  assert.equal(apiCalls, 0, 'gallery must not mount authentication or call an API')
  assert.deepEqual(await evaluate('[...document.querySelectorAll("select option")].map(x=>x.textContent.slice(0,3))'), ['T01','T02','T03','T04','T05','T06','T07','T08'])
  for (let i = 0; i < 8; i++) {
    await choose(i)
    assert.equal(await evaluate('[...document.querySelectorAll(".template-gallery-conversation button")].every(b=>b.disabled)'), true)
    assert.equal(await evaluate('document.querySelectorAll(".template-gallery-conversation a[href]").length'), 0)
    assert.equal(await evaluate('[...document.querySelectorAll("img")].every(i=>i.complete && i.naturalWidth>0)'), true)
  }
  assert.equal(await evaluate('document.querySelectorAll(".state-board > .state").length'), 6)
  await choose(6)
  for (const [width, height] of [[1440,1100],[1024,900],[768,900],[390,844]]) {
    await send('Emulation.setDeviceMetricsOverride', { width, height, deviceScaleFactor: 1, mobile: false })
    assert.equal(await evaluate('document.documentElement.scrollWidth <= innerWidth'), true, `gallery overflow at ${width}`)
  }
  await send('Emulation.setDeviceMetricsOverride', { width: 1440, height: 1100, deviceScaleFactor: 1, mobile: false })
  await mkdir('node_modules/.tmp/template-evidence', { recursive: true })
  const screenshot = await send('Page.captureScreenshot', { format: 'png', captureBeyondViewport: false })
  await writeFile('node_modules/.tmp/template-evidence/web-t07.png', Buffer.from(screenshot.data, 'base64'))
  await go('/app/chat')
  await until('Boolean(document.getElementById("chat-message"))', 'authenticated fixture chat')
  async function question(value) {
    await evaluate(`(()=>{const t=document.getElementById('chat-message');Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype,'value').set.call(t,${JSON.stringify(value)});t.dispatchEvent(new Event('input',{bubbles:true}))})()`)
    await evaluate('document.querySelector(".chat-composer").requestSubmit()')
  }
  await question('First synthetic question')
  await until('Boolean(document.querySelector(".template-table-scroll table"))', 'all structured blocks rendered')
  assert.equal(await evaluate('Boolean(document.querySelector(".template-checklist")) && document.querySelectorAll(".template-faq").length>0'), true)
  assert.equal(await evaluate('window.__templateAttack || 0'), 0)
  assert.equal(await evaluate('document.querySelectorAll(".template-bubble script,.template-bubble img,.template-bubble iframe,.template-bubble a").length'), 0)
  await evaluate('document.fonts.ready')
  assert.equal(await evaluate('document.fonts.check(\'15px "GovAI Sinhala"\') && document.fonts.check(\'15px "GovAI Tamil"\')'), true)
  assert.equal(await evaluate('document.querySelectorAll(".template-table-scroll th[scope=col]").length'), 2)
  assert.equal(await evaluate('document.querySelectorAll("strong .template-inline-citation").length > 0'), true)
  assert.equal(await evaluate('[...document.querySelectorAll(".template-missing-citation")].find(x=>x.getAttribute("aria-label")==="Source 99 unavailable")?.textContent'), '[99]')
  assert.equal(await evaluate('[...document.querySelectorAll(".template-missing-citation")].find(x=>x.getAttribute("aria-label")==="Source 01 unavailable")?.textContent'), '[01]')
  await send('Emulation.setDeviceMetricsOverride', { width: 390, height: 844, deviceScaleFactor: 1, mobile: false })
  assert.equal(await evaluate('document.documentElement.scrollWidth <= innerWidth'), true)
  assert.equal(await evaluate('document.querySelector(".template-table-scroll").scrollWidth > document.querySelector(".template-table-scroll").clientWidth'), true)
  await send('Emulation.setDeviceMetricsOverride', { width: 1440, height: 1100, deviceScaleFactor: 1, mobile: false })
  await evaluate('document.querySelector(".template-inline-citation").click()')
  await until('Boolean(document.querySelector("dialog[open]"))', 'inline citation')
  assert.equal(await evaluate('document.querySelector("dialog[open]").innerText.includes("Page 2")'), true)
  await evaluate('[...document.querySelectorAll("dialog button")].find(x=>x.getAttribute("aria-label")?.startsWith("Show source 2:")).click()')
  await until('document.querySelector("dialog[open] h2")?.textContent === "Source 2"', 'switch evidence source')
  assert.equal(await evaluate('document.querySelector("dialog[open]").innerText.includes("Page information is unavailable.")'), true)
  assert.equal(await evaluate('document.querySelector("dialog[open]").innerText.includes("Document preview unavailable")'), true)
  assert.equal(await evaluate('document.querySelector("dialog[open]").innerText.includes("https://sources.example.test/document")'), true)
  assert.equal(await evaluate('document.querySelectorAll("dialog[open] img,dialog[open] script,dialog[open] iframe,dialog[open] a[href]").length'), 0)
  assert.equal(await evaluate('window.__templateAttack || 0'), 0)
  await send('Emulation.setDeviceMetricsOverride', { width: 390, height: 600, deviceScaleFactor: 1, mobile: false })
  assert.equal(await evaluate('(()=>{const r=document.querySelector("dialog[open]").getBoundingClientRect();return r.left>=0&&r.right<=innerWidth&&r.top>=0&&r.bottom<=innerHeight})()'), true, 'source panel fits a narrow short screen')
  await send('Emulation.setDeviceMetricsOverride', { width: 1440, height: 1100, deviceScaleFactor: 1, mobile: false })
  const evidenceScreenshot = await send('Page.captureScreenshot', { format: 'png', captureBeyondViewport: false })
  await writeFile('node_modules/.tmp/template-evidence/web-source-panel.png', Buffer.from(evidenceScreenshot.data, 'base64'))
  await send('Input.dispatchKeyEvent', { type: 'keyDown', key: 'Tab', code: 'Tab', windowsVirtualKeyCode: 9 })
  await send('Input.dispatchKeyEvent', { type: 'keyUp', key: 'Tab', code: 'Tab', windowsVirtualKeyCode: 9 })
  assert.equal(await evaluate('document.querySelector("dialog[open]").contains(document.activeElement)'), true)
  await send('Input.dispatchKeyEvent', { type: 'keyDown', key: 'Escape', code: 'Escape', windowsVirtualKeyCode: 27 })
  await send('Input.dispatchKeyEvent', { type: 'keyUp', key: 'Escape', code: 'Escape', windowsVirtualKeyCode: 27 })
  await until('!document.querySelector("dialog[open]")', 'source closed')
  assert.equal(await evaluate('document.activeElement === document.querySelector(".template-inline-citation")'), true)
  await question('Second synthetic question')
  await until('document.body.innerText.includes("Legacy fallback survives")', 'unknown extension fallback')
  await evaluate('[...document.querySelectorAll(".template-sources button")].at(-1).click()')
  await until('Boolean(document.querySelector("dialog[open]"))', 'second message source')
  assert.equal(await evaluate('document.querySelector("dialog[open]").innerText.includes("Other message document")'), true)
  assert.equal(await evaluate('document.querySelector("dialog[open]").innerText.includes("Page 8")'), true)
  await evaluate('document.querySelector("dialog[open] button").click()')
  await evaluate('Object.defineProperty(navigator,"clipboard",{configurable:true,value:{writeText:async()=>{throw Error("Synthetic permission denial")}}})')
  await evaluate('[...document.querySelectorAll(".template-controls button")].at(-1).click()')
  await until('Boolean(document.querySelector("dialog[open] textarea"))', 'manual copy fallback')
  assert.equal(await evaluate('document.querySelector("dialog[open] textarea").value.includes("Other message document")'), true)
  assert.equal(await evaluate('document.querySelector("dialog[open] textarea").value.includes("Legacy fallback survives")'), true)
  assert.equal(await evaluate('localStorage.length + sessionStorage.length'), 0)
  assert.deepEqual(errors, [])
  assert.equal(b.exceptions.length, 0)
  console.log('PASS: T01–T08 gallery isolation, source dialog keyboard/focus, disabled external actions, responsive widths, six live-rendered block fixtures, inert HTML/URLs, per-message evidence and legacy fallback. Synthetic HTTP fixtures only.')
} catch (error) {
  console.error('Template browser diagnostic:', JSON.stringify({ errors, exceptions: b.exceptions }))
  throw error
} finally { b.close() }
