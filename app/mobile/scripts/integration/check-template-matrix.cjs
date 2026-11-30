const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const ts = require('typescript');
const root = path.resolve(__dirname, '../..');
let states = [], cursor = 0;
const react = { useState(initial) { const i=cursor++; if(!(i in states))states[i]=initial; return [states[i],value=>{states[i]=value;}]; } };
const jsx = (type,props)=>({type,props:props||{}});
const native=Object.fromEntries(['Modal','Pressable','ScrollView','Text','View','Image','ActivityIndicator'].map(name=>[name,name]));
native.StyleSheet={create:value=>value};
const stubs={react,'react/jsx-runtime':{jsx,jsxs:jsx},'react-native':native,'react-native-safe-area-context':{SafeAreaView:'SafeAreaView'}};
const cache = new Map();
function load(file) {
  file=path.resolve(root,file);
  if(/\.(png|jpg|ttf)$/.test(file))return 1;
  if(!path.extname(file))file+=fs.existsSync(file+'.ts')?'.ts':'.tsx';
  if(cache.has(file))return cache.get(file).exports;
  const module={exports:{}};cache.set(file,module);
  const code=ts.transpileModule(fs.readFileSync(file,'utf8'),{compilerOptions:{module:ts.ModuleKind.CommonJS,target:ts.ScriptTarget.ES2022,jsx:ts.JsxEmit.ReactJSX}}).outputText;
  new Function('require','module','exports',code)(id=>Object.hasOwn(stubs,id)?stubs[id]:load(path.resolve(path.dirname(file),id)),module,module.exports);
  return module.exports;
}
function flatten(node,result=[]) {
  if(node==null||typeof node==='boolean')return result;
  if(Array.isArray(node)){node.forEach(child=>flatten(child,result));return result;}
  if(typeof node!=='object'){result.push(String(node));return result;}
  if(typeof node.type==='function')return flatten(node.type(node.props),result);
  result.push(node);
  if(node.type!=='Modal'||node.props.visible)flatten(node.props.children,result);
  return result;
}
const style=value=>Array.isArray(value)?Object.assign({},...value.map(style)):value&&typeof value==='object'?value:{};
const {parsePresentation,responseCopyText,languageFont}=load('services/messageTemplates');
const {MessageTemplateRenderer}=load('components/MessageTemplateRenderer');
const matrix=JSON.parse(fs.readFileSync(path.join(__dirname,'template-matrix.fixture.json'),'utf8'));
for(const fixture of matrix.cases){
  states=[];cursor=0;
  const reply=fixture.reply;
  assert.equal(Boolean(parsePresentation(reply.presentation,reply.sources)),fixture.valid,fixture.id);
  const tree=flatten(MessageTemplateRenderer(reply));
  assert.ok(tree.find(n=>n.type==='View'),fixture.id);
  assert.ok(!tree.some(n=>n.type==='WebView'||n.props?.dangerouslySetInnerHTML||n.props?.href));
  for(const text of tree.filter(n=>n.type==='Text')){
    assert.notEqual(text.props.allowFontScaling,false,'system font scaling stays enabled');
    assert.equal(text.props.maxFontSizeMultiplier,undefined,'text growth is not capped');
    assert.equal(text.props.numberOfLines,undefined,'guidance is not truncated');
  }
  for(const button of tree.filter(n=>n.type==='Pressable')){
    assert.ok(button.props.accessibilityLabel,'source/copy controls have names');
    assert.ok(style(button.props.style).minHeight>=48,'source/copy minimum target height');
  }
  if(!fixture.valid&&reply.answer)for(const line of reply.answer.split('\n').filter(Boolean))assert.ok(tree.includes(line),'full legacy fallback remains readable');
  assert.ok(responseCopyText(reply.answer,reply.presentation,reply.sources).includes(reply.answer));
}
assert.equal(languageFont('සිංහල'),'Yaldevi_400Regular');
assert.equal(languageFont('தமிழ்'),'NotoSansTamil_400Regular');
assert.equal(languageFont('English'),'Inter_400Regular');

// Trusted client-side action-slot placeholder. No external action binding exists.
states=[];cursor=0;
const slot=jsx('View',{testID:'ga289-action-slot',children:jsx('Pressable',{disabled:true,accessibilityLabel:'Disconnected action placeholder',style:{minHeight:48},children:jsx('Text',{children:'Unavailable'})})});
const slotTree=flatten(MessageTemplateRenderer({answer:'Legacy guidance',sources:[],children:slot}));
assert.ok(slotTree.find(n=>n.props?.testID==='ga289-action-slot'));
assert.ok(slotTree.find(n=>n.props?.accessibilityLabel==='Disconnected action placeholder').props.disabled);

global.__DEV__=true;
const previousFlag=process.env.EXPO_PUBLIC_MESSAGE_TEMPLATES_PREVIEW;
process.env.EXPO_PUBLIC_MESSAGE_TEMPLATES_PREVIEW='1';
const Page=load('pages/MessageTemplatesPreviewScreen').default;
try {
  for(let index=0;index<8;index++){
    states=[index];cursor=0;
    const tree=flatten(Page({onExit(){}}));
    assert.ok(tree.some(node=>node.type==='Text'&&flatten(node.props.children).filter(value=>typeof value==='string').join('')===`${index+1}/8`),'eight retained gallery variants');
    assert.equal(tree.filter(n=>n.type==='Pressable'&&/^T\d\d:/.test(n.props.accessibilityLabel||'')).length,8);
    const rootView=tree.find(n=>n.type==='SafeAreaView');
    assert.deepEqual(rootView.props.edges,['top','left','right','bottom'],'one safe-area owner in gallery');
    for(const action of tree.filter(n=>n.type==='Pressable'&&n.props.accessibilityLabel?.includes('Disconnected preview only.')))assert.equal(action.props.disabled,true);
    assert.ok(tree.find(n=>n.type==='ScrollView'&&!n.props.horizontal),'content can scroll naturally');
  }
} finally {
  if(previousFlag===undefined)delete process.env.EXPO_PUBLIC_MESSAGE_TEMPLATES_PREVIEW;
  else process.env.EXPO_PUBLIC_MESSAGE_TEMPLATES_PREVIEW=previousFlag;
}
console.log(`PASS: ${matrix.cases.length} native renderer/fallback fixtures, T01–T08 gallery trees, safe content, multilingual font selection, uncapped text, named 48 dp controls and disconnected action slot. Stub component trees; physical layout, glyph shaping and screen readers remain unverified.`);
