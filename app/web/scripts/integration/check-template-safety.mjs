import assert from 'node:assert/strict'
import { mkdtempSync, writeFileSync, unlinkSync, rmdirSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { compileFixture } from '../../../testing/compileFixture.cjs'
import { parseSafeMarkdown, readableMarkdownLinks } from '../../src/services/messageTemplates.ts'

assert.equal(readableMarkdownLinks('[Official](https://example.test)'), 'Official (https://example.test)')
assert.equal(readableMarkdownLinks('[Unsafe](javascript:alert)'), 'Unsafe (javascript:alert)')
assert.equal(readableMarkdownLinks('[1] and [2]'), '[1] and [2]')
assert.equal(readableMarkdownLinks('[missing](destination'), '[missing](destination')
assert.equal(readableMarkdownLinks('[first](one) then [second](two)'), 'first (one) then second (two)')
for (const input of ['['.repeat(32000), '[' + ' '.repeat(32000), '[name](' + '('.repeat(32000)]) {
  assert.equal(readableMarkdownLinks(input), input, 'malformed content stays literal')
}
assert.equal(parseSafeMarkdown('# Heading')[0].kind, 'heading')
assert.equal(parseSafeMarkdown('####### Literal')[0].kind, 'paragraph')
assert.equal(parseSafeMarkdown('| A | B |\n| :--- | ---: |\n| One | Two |')[0].kind, 'table')
assert.equal(parseSafeMarkdown('| A | B |\n| -- | --- |')[0].kind, 'paragraph')

const directory = mkdtempSync(join(tmpdir(), 'govai-fixture-fence-'))
const external = join(directory, 'external.ts')
try {
  writeFileSync(external, 'throw new Error("must not execute")')
  assert.throws(() => compileFixture(external, { transpileModule() { throw Error('must not compile') } }, () => {}, { exports: {} }), /inside this repository/)
} finally { unlinkSync(external); rmdirSync(directory) }
console.log('PASS: inert links, malformed long Markdown, headings/table delimiters and test-loader repository boundary.')
