import './testTabSession.mjs'
import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import { parsePresentation, parseSafeMarkdown } from '../../src/services/messageTemplates.ts'
import { templateExamples } from '../../src/components/chatTemplates/gallery/examples.ts'
import { sendChat } from '../../src/services/chatApi.ts'

const fixture = JSON.parse(await readFile(new URL('./template-contract.fixture.json', import.meta.url), 'utf8'))
assert.deepEqual(parsePresentation(fixture.presentation, fixture.sources), fixture.presentation)
for (const mutate of [
  p => { p.version = 9 }, p => { p.blocks[0].type = 'office' }, p => { p.blocks[0].html = '<script>run()</script>' },
  p => { p.blocks[0].onClick = 'run()' }, p => { p.blocks[0].source_numbers = [99] }, p => { p.blocks[0].source_numbers = [1, 1] },
  p => { p.blocks[1].id = p.blocks[0].id }, p => { p.blocks[0].markdown = null }, p => { p.blocks[0].markdown = '€'.repeat(4001) },
  p => { p.blocks.find(b => b.type === 'table').rows[0].push('ragged') }, p => { p.blocks.find(b => b.type === 'notice').date = '2026-02-30' },
]) { const p = structuredClone(fixture.presentation); mutate(p); assert.equal(parsePresentation(p, fixture.sources), undefined) }
const boundary = structuredClone(fixture.presentation)
boundary.blocks[0].markdown = '€'.repeat(4000)
assert.ok(parsePresentation(boundary, fixture.sources))
assert.deepEqual(templateExamples.map(e => e.id), ['T01','T02','T03','T04','T05','T06','T07','T08'])
const templateNames = [
  'T01StepByStepTemplate', 'T02OfficeLocationTemplate', 'T03OfficeDirectoryTemplate',
  'T04ContactDetailsTemplate', 'T05OfficialWebsiteTemplate', 'T06DocumentTemplate',
  'T07CombinedServiceTemplate', 'T08FallbackStatesTemplate',
]
const registry = await readFile(new URL('../../src/components/chatTemplates/registry.ts', import.meta.url), 'utf8')
for (const [index, name] of templateNames.entries()) {
  const source = await readFile(new URL(`../../src/components/chatTemplates/variants/${name}.tsx`, import.meta.url), 'utf8')
  assert.ok(source.includes(`export function ${name}(`), `${name} is a standalone exported component`)
  assert.ok(registry.includes(`{ id: 'T0${index + 1}', component: ${name} }`), 'stable ID resolves to the correct component')
  assert.equal(source.includes('dangerouslySetInnerHTML'), false)
}
const markdown = parseSafeMarkdown('# Heading\n**Bold**\n1. First\n- Item\n| Option | Fee |\n| --- | --- |\n| Example | Unknown |')
assert.equal(markdown[0].kind, 'heading')
assert.equal(markdown.filter(p => p.kind === 'list').length, 2)
assert.deepEqual(markdown.find(p => p.kind === 'table').rows, [['Example', 'Unknown']])
const original = globalThis.fetch
try {
  let result = fixture
  globalThis.fetch = async (url, options) => {
    assert.equal(options.credentials, 'include')
    assert.equal(options.headers['X-GovAI-Web'], '1')
    if (String(url).endsWith('/csrf')) return Response.json({ csrf_token: 'A'.repeat(43) })
    assert.equal(options.headers['X-CSRF-Token'], 'A'.repeat(43))
    return Response.json(result)
  }
  assert.deepEqual((await sendChat('Sample', new AbortController().signal)).presentation, fixture.presentation)
  result = { ...fixture, presentation: { version: 100 } }
  const fallback = await sendChat('Sample', new AbortController().signal)
  assert.equal(fallback.presentation, undefined)
  assert.equal(fallback.answer, fixture.answer)
  result = { ...fixture, presentation: { version: 1, blocks: [{ id: 'huge', type: 'text', markdown: 'x'.repeat(70000) }] } }
  await assert.rejects(sendChat('Sample', new AbortController().signal), error => error.status === 502)
} finally { globalThis.fetch = original }
console.log('PASS: six-template shared fixture, Unicode bounds, invalid/unknown fallback, Markdown structure, T01–T08 catalog and unchanged cookie/CSRF transport.')
