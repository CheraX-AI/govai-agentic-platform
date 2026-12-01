import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import { readFileSync } from 'node:fs'
import { createRequire } from 'node:module'
import { fileURLToPath } from 'node:url'
import { resolve, dirname, extname } from 'node:path'
import { parsePresentation, responseCopyText } from '../../src/services/messageTemplates.ts'

// Native Metro resolves extensionless TS imports. Compile pure native services
// in memory for Node comparison, without changing product module resolution.
const ts=createRequire(import.meta.url)('typescript')
const modules=new Map()
function loadNative(file){
  if(!extname(file))file+='.ts'
  if(modules.has(file))return modules.get(file).exports
  const module={exports:{}};modules.set(file,module)
  const code=ts.transpileModule(readFileSync(file,'utf8'),{compilerOptions:{module:ts.ModuleKind.CommonJS,target:ts.ScriptTarget.ES2022}}).outputText
  new Function('require','module','exports',code)(name=>loadNative(resolve(dirname(file),name)),module,module.exports)
  return module.exports
}
const {parsePresentation:mobileParse,responseCopyText:mobileCopy}=loadNative(fileURLToPath(new URL('../../../mobile/services/messageTemplates.ts',import.meta.url)))

const matrix = JSON.parse(await readFile(new URL('./template-matrix.fixture.json', import.meta.url), 'utf8'))
const mobileMatrix = JSON.parse(await readFile(new URL('../../../mobile/scripts/integration/template-matrix.fixture.json', import.meta.url), 'utf8'))
assert.deepEqual(matrix, mobileMatrix, 'both clients exercise identical cases')
const core = JSON.parse(await readFile(new URL('./template-contract.fixture.json', import.meta.url), 'utf8'))
const shared = JSON.parse(await readFile(new URL('../../../../backend/pkg/chatcontract/testdata/presentation.json', import.meta.url), 'utf8'))
assert.ok(parsePresentation(shared.presentation, shared.sources), 'older shared Go fixture remains compatible')
assert.deepEqual(core.presentation.blocks.map(({id,type})=>({id,type})), shared.presentation.blocks.map(({id,type})=>({id,type})), 'English fixture retains shared block contract')
let compared = 0
function compare(presentation, sources, valid, label) {
  const web = parsePresentation(presentation, sources), mobile = mobileParse(presentation, sources)
  assert.deepEqual(web, mobile, label)
  assert.equal(Boolean(web), valid, label)
  compared++
}
for (const fixture of matrix.cases) {
  const { answer, sources, presentation } = fixture.reply
  compare(presentation, sources, fixture.valid, fixture.id)
  assert.equal(responseCopyText(answer, presentation, sources), mobileCopy(answer, presentation, sources), `copy parity: ${fixture.id}`)
  if (fixture.valid) {
    const accepted = parsePresentation(presentation, sources)
    accepted.blocks[0].id = 'changed-copy'
    assert.notEqual(presentation.blocks[0].id, 'changed-copy', 'accepted data is detached')
  } else if (answer) assert.ok(responseCopyText(answer, presentation, sources).startsWith(answer), 'complete legacy answer survives')
}
for (const [count,valid] of [[1,true],[20,true],[21,false]]) compare({version:1,blocks:Array.from({length:count},(_,i)=>({id:`b${i}`,type:'text',markdown:'Example'}))},[],valid,`block count ${count}`)
for (const [length,valid] of [[1,true],[64,true],[65,false]]) compare({version:1,blocks:[{id:'a'.repeat(length),type:'text',markdown:'Example'}]},[],valid,`ID length ${length}`)
for (const [text,valid] of [['😀'.repeat(4000),true],['😀'.repeat(4001),false],['\ud800',false],['\udfff',false]]) compare({version:1,blocks:[{id:'unicode',type:'text',markdown:text}]},[],valid,'Unicode boundary')
for (const [columns,rows,valid] of [[8,30,true],[9,30,false],[8,31,false]]) compare({version:1,blocks:[{id:'table',type:'table',columns:Array.from({length:columns},(_,i)=>({id:`c${i}`,label:`Column ${i}`})),rows:Array.from({length:rows},()=>Array(columns).fill('Cell'))}]},[],valid,`table ${columns}x${rows}`)
for (const [date,valid] of [['2024-02-29',true],['2026-02-29',false],['2026-13-01',false]]) compare({version:1,blocks:[{id:'notice',type:'notice',text:'Example',severity:'info',date,date_label:'Date'}]},[],valid,`date ${date}`)
const oversized={version:1,blocks:Array.from({length:20},(_,i)=>({id:`large${i}`,type:'text',markdown:'x'.repeat(4000)}))}
compare(oversized,[],false,'overall presentation byte budget')
// Deterministic malformed shapes; no randomness or external fuzzing dependency.
for (let i=0;i<6;i++) {
  const block={id:`case${i}`,type:'text',markdown:'Example'}
  const mode=i%6
  if(mode===0) block.markdown=null
  if(mode===1) block.source_numbers=[101]
  if(mode===2) block.id='bad id'
  if(mode===3) block.script='bad()'
  if(mode===4) block.type='future-action'
  if(mode===5) block.markdown=[]
  compare({version:1,blocks:[block]},[],false,`malformed case ${i}`)
}
for (const [type,field] of [['text','markdown'],['procedure','steps'],['checklist','items'],['table','rows'],['notice','text'],['faq','items']]) {
  const block=structuredClone(core.presentation.blocks.find(item=>item.type===type))
  delete block[field]
  compare({version:1,blocks:[block]},core.sources,false,`missing ${type}.${field}`)
}
console.log(`PASS: ${compared} web/mobile contract parity and boundary cases, shared Go fixture compatibility, English/hostile strings, unknown action fallback and structured-copy parity. Synthetic fixtures only.`)
