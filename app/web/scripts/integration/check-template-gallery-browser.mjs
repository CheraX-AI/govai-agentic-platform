import assert from 'node:assert/strict'
import { mkdir, writeFile } from 'node:fs/promises'
import { openBrowser, origin, frontendFixturePatterns } from './browserHarness.mjs'

// Visual-template reorganization regression: no login or live API dependency.
const browser = await openBrowser()
const { send, evaluate, until, go } = browser
let apiCalls = 0
const errors = []
const folder = 'node_modules/.tmp/template-gallery'
await mkdir(folder, { recursive: true })
browser.socket.addEventListener('message', ({ data }) => {
  const event = JSON.parse(data)
  if (event.method !== 'Fetch.requestPaused' || new URL(event.params.request.url).origin === origin) return
  apiCalls++
  void send('Fetch.fulfillRequest', { requestId: event.params.requestId, responseCode: 503, body: '' }).catch(error => errors.push(error.message))
})
try {
  await send('Fetch.enable', { patterns: [...frontendFixturePatterns, { urlPattern: 'https://localhost:5001/*' }] })
  await go('/preview/templates')
  await until('Boolean(document.querySelector("select"))', 'template gallery')
  await evaluate('document.fonts.ready')
  for (const [width, height] of [[1440, 900], [1024, 768], [768, 900], [390, 600], [320, 568]]) {
    await send('Emulation.setDeviceMetricsOverride', { width, height, deviceScaleFactor: 1, mobile: false })
    for (let index = 0; index < 8; index++) {
      await evaluate(`(() => { const select = document.querySelector('select'); select.value = '${index}'; select.dispatchEvent(new Event('change', { bubbles: true })); })()`)
      await until(`document.querySelector('.template-gallery-count')?.textContent === '${index + 1}/8'`, 'selected template')
      assert.equal(await evaluate('document.documentElement.scrollWidth <= innerWidth'), true, `T0${index + 1}: ${width}px overflow`)
      assert.equal(await evaluate('[...document.querySelectorAll(".template-gallery-conversation button")].every(button => button.disabled)'), true, 'preview actions stay disconnected')
      assert.equal(await evaluate('document.querySelectorAll(".template-gallery-conversation a[href], .template-gallery-conversation iframe").length'), 0)
    }
    const screenshot = await send('Page.captureScreenshot', { format: 'png', captureBeyondViewport: false })
    await writeFile(`${folder}/t08-${width}.png`, Buffer.from(screenshot.data, 'base64'))
  }
  assert.equal(apiCalls, 0, 'template selection never calls authentication or the agent')
  assert.deepEqual(errors, [])
  assert.deepEqual(browser.exceptions, [])
  console.log(`PASS: T01–T08 browser gallery at five widths (40 selections), no page overflow, disconnected actions, no API calls or runtime exceptions. Screenshots: ${folder}.`)
} finally {
  browser.close()
}
