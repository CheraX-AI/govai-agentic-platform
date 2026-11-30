const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const ts = require('typescript');
const root = path.resolve(__dirname, '../..');
function loader(stubs = {}) {
  const cache = {};
  return function load(file) {
    file = path.resolve(root, file);
    if (!path.extname(file)) file += fs.existsSync(file + '.ts') ? '.ts' : '.tsx';
    if (cache[file]) return cache[file].exports;
    const module = { exports: {} }; cache[file] = module;
    const output = ts.transpileModule(fs.readFileSync(file, 'utf8'), { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022, jsx: ts.JsxEmit.ReactJSX } }).outputText;
    new Function('require', 'module', 'exports', output)(id => Object.hasOwn(stubs, id) ? stubs[id] : load(path.resolve(path.dirname(file), id)), module, module.exports);
    return module.exports;
  };
}
const load = loader();
const { parsePresentation, parseSafeMarkdown } = load('services/messageTemplates');
const contract = JSON.parse(fs.readFileSync(path.join(__dirname, 'template-contract.fixture.json'), 'utf8'));
assert.deepEqual(parsePresentation(contract.presentation, contract.sources), contract.presentation);
assert.equal(parsePresentation(undefined, []), undefined);
const clone = () => JSON.parse(JSON.stringify(contract.presentation));
for (const mutate of [
  p => { p.version = 2; }, p => { p.blocks[0].type = 'office'; }, p => { p.blocks[0].html = '<script>run()</script>'; },
  p => { p.blocks[0].onPress = 'run()'; }, p => { p.blocks[0].source_numbers = [99]; }, p => { p.blocks[0].source_numbers = [1, 1]; },
  p => { p.blocks[1].id = p.blocks[0].id; }, p => { p.blocks[0].markdown = null; },
  p => { p.blocks.find(b => b.type === 'table').rows[0].push('ragged'); },
  p => { p.blocks.find(b => b.type === 'notice').date = '2026-02-30'; },
  p => { delete p.blocks.find(b => b.type === 'notice').date_label; },
  p => { p.blocks[0].markdown = 'අ'.repeat(4001); }, p => { p.blocks[0].markdown = '\ud800'; },
  p => { p.blocks[0].source_numbers = null; },
]) { const p = clone(); mutate(p); assert.equal(parsePresentation(p, contract.sources), undefined); }
const valid = clone(); valid.blocks[0].markdown = 'අ'.repeat(4000); assert.ok(parsePresentation(valid, contract.sources));
const detached = parsePresentation(contract.presentation, contract.sources); detached.blocks[0].markdown = 'changed'; assert.notEqual(contract.presentation.blocks[0].markdown, 'changed');
const markdown = '# Steps\n\n**Prepare** your documents.\n1. Read the guide\n- Keep a copy\n\n| Type | Fee |\n| --- | --- |\n| Sample | Unknown |';
const parts = parseSafeMarkdown(markdown);
assert.equal(parts[0].kind, 'heading'); assert.equal(parts.filter(p => p.kind === 'list').length, 2);
assert.deepEqual(parts.find(p => p.kind === 'table').rows, [['Sample', 'Unknown']]);
assert.equal(parseSafeMarkdown('')[0].text, 'No answer was returned.');
assert.equal(parseSafeMarkdown('Line\n'.repeat(601)).length, 1);

let states = [], cursor = 0;
const state = { useState(initial) { const index = cursor++; if (!(index in states)) states[index] = initial; return [states[index], value => { states[index] = value; }]; } };
const jsx = (type, props) => ({ type, props: props || {} });
const uiLoad = loader({ react: state, 'react/jsx-runtime': { jsx, jsxs: jsx }, 'react-native': { Modal: 'Modal', Pressable: 'Pressable', ScrollView: 'ScrollView', Text: 'Text', View: 'View', StyleSheet: { create: value => value } } });
const { MessageTemplateRenderer } = uiLoad('components/MessageTemplateRenderer');
function flatten(node, result = []) {
  if (node == null || typeof node === 'boolean') return result;
  if (Array.isArray(node)) { node.forEach(n => flatten(n, result)); return result; }
  if (typeof node !== 'object') { result.push(String(node)); return result; }
  if (typeof node.type === 'function') return flatten(node.type(node.props), result);
  result.push(node);
  if (node.type !== 'Modal' || node.props.visible) flatten(node.props.children, result);
  return result;
}
function render(props) { cursor = 0; return flatten(MessageTemplateRenderer(props)); }
const props = { answer: 'Fallback [1]', presentation: contract.presentation, sources: contract.sources };
let tree = render(props);
const opener = tree.find(n => n.type === 'Pressable' && n.props.accessibilityLabel?.startsWith('Open source 1:'));
assert.ok(opener); assert.ok(opener.props.style.minHeight >= 48);
opener.props.onPress(); tree = render(props);
assert.ok(tree.find(n => n.type === 'Modal' && n.props.visible));
assert.ok(tree.includes(contract.sources[0].title));
tree.find(n => n.type === 'Pressable' && n.props.accessibilityLabel === 'Close source or copy panel').props.onPress();
tree = render({ answer: '<script>run()</script> [bad](javascript:run)', presentation: { version: 9 }, sources: [] });
assert.ok(tree.some(n => typeof n === 'string' && n.includes('<script>')));
assert.ok(!tree.some(n => n.type === 'WebView' || n.props?.href || n.props?.dangerouslySetInnerHTML));
states = []; tree = render({ answer: 'Second message', sources: [{ number: 1, title: 'Other message document', page: 8 }] });
tree.find(n => n.type === 'Pressable' && n.props.accessibilityLabel?.startsWith('Open source 1:')).props.onPress();
tree = render({ answer: 'Second message', sources: [{ number: 1, title: 'Other message document', page: 8 }] });
assert.ok(tree.includes('Other message document')); assert.ok(!tree.includes(contract.sources[0].title));
states = []; tree = render(props);
tree.find(n => n.type === 'Pressable' && n.props.accessibilityLabel === 'Select response text to copy').props.onPress();
tree = render(props);
assert.ok(tree.includes('Copy response'));
assert.ok(tree.some(n => typeof n === 'string' && n.includes('Fallback [1]') && n.includes(contract.sources[0].title)));
for (const block of contract.presentation.blocks) {
  states = [];
  const rendered = render({ ...props, presentation: { version: 1, blocks: [block] } });
  assert.ok(rendered.find(n => n.type === 'View'), block.type);
  if (block.type === 'table') assert.ok(rendered.find(n => n.type === 'ScrollView' && n.props.horizontal));
}
const { templateExamples } = load('services/templatePreviewData');
assert.deepEqual(templateExamples.map(t => t.id), ['T01','T02','T03','T04','T05','T06','T07','T08']);
for (const example of templateExamples) if (example.presentation) assert.ok(parsePresentation(example.presentation, []), example.id);

// GA-261: inline/bold citation controls, correct message-local evidence and
// unavailable references. This is a component tree, not a native device engine.
const evidenceProps = {
  answer: '**Known [1]** and another source [2]. Missing [99]. Noncanonical [01].',
  sources: [{ number: 1, title: 'First source', page: 7 }, { number: 2, title: 'Second source', url: 'https://sources.example.test/document' }],
};
states = []; tree = render(evidenceProps);
const inlineSource = tree.find(n => n.type === 'Pressable' && n.props.accessibilityLabel === 'Open source 1: First source');
assert.ok(inlineSource); assert.ok(inlineSource.props.style.minHeight >= 48);
assert.ok(tree.find(n => n.type === 'Text' && n.props.accessibilityLabel === 'Source 99 unavailable'));
assert.ok(tree.find(n => n.type === 'Text' && n.props.accessibilityLabel === 'Source 01 unavailable'));
inlineSource.props.onPress(); tree = render(evidenceProps);
assert.ok(tree.includes('Page 7'));
const switchSource = tree.find(n => n.type === 'Pressable' && n.props.accessibilityLabel === 'Show source 2: Second source');
assert.ok(switchSource.props.style[0].minHeight >= 48);
switchSource.props.onPress(); tree = render(evidenceProps);
assert.ok(tree.includes('Second source'));
assert.ok(tree.includes('Page information is unavailable.'));
assert.ok(tree.includes('Document preview unavailable'));
assert.ok(tree.includes('https://sources.example.test/document'));
assert.ok(!tree.some(n => n.props?.href || n.type === 'WebView'));
tree = render({ answer: 'Another answer', sources: [{ number: 2, title: 'Different message source', page: 11 }] });
assert.ok(tree.includes('Different message source')); assert.ok(!tree.includes('Second source'));
tree = render({ answer: 'Evidence was removed', sources: [] });
assert.ok(tree.includes('Source information is unavailable.')); assert.ok(!tree.includes('Different message source'));
tree.find(n => n.type === 'Modal').props.onRequestClose(); tree = render({ answer: 'No evidence', sources: [] });
assert.ok(!tree.find(n => n.type === 'Modal').props.visible);
assert.ok(tree.includes('No source information was returned with this answer.'));

(async () => {
  const { sendChat } = load('services/chatApi');
  let sent;
  const reply = await sendChat('https://core.example.test', 'synthetic-access', 'A question', new AbortController().signal, async (url, options) => { sent = options; return Response.json(contract); });
  assert.ok(reply.presentation); assert.equal(sent.headers.Authorization, 'Bearer synthetic-access'); assert.equal(sent.credentials, 'omit');
  const fallback = await sendChat('https://core.example.test', 'synthetic-access', 'A question', new AbortController().signal, async () => Response.json({ ...contract, presentation: { version: 99 } }));
  assert.equal(fallback.presentation, undefined); assert.equal(fallback.answer, contract.answer);
  console.log('PASS: shared contract fixture, validation/fallback, Unicode limits, safe Markdown/table structure, message-local source/copy panels, native transport and only T01–T08 gallery entries. Synthetic component tree; no device/a11y-engine claim.');
})().catch(error => { console.error(error); process.exitCode = 1; });
