const { compileFixture } = require('../../../testing/compileFixture.cjs');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const ts = require('typescript');
const root = path.resolve(__dirname, '../..');
global.__DEV__ = false;
global.requestAnimationFrame = callback => { callback(); return 0; };
let slots = [], cursor = 0;
const hooks = {
  useState(initial) { const i = cursor++; if (!(i in slots)) slots[i] = typeof initial === 'function' ? initial() : initial; return [slots[i], value => { slots[i] = typeof value === 'function' ? value(slots[i]) : value; }]; },
  useRef(initial) { const i = cursor++; return slots[i] ??= { current: initial }; },
  useEffect() { cursor++; },
};
const jsx = (type, props) => ({ type, props: props || {} });
const native = Object.fromEntries(['Text','View','Image','Pressable','ScrollView','TextInput','ActivityIndicator'].map(name => [name, name]));
Object.assign(native, { AccessibilityInfo: { announceForAccessibility() {} }, StyleSheet: { create: value => value }, Keyboard: { dismiss() {} }, Animated: { Value: class { setValue() {} stopAnimation() {} } } });
const stubs = {
  react: hooks, 'react/jsx-runtime': { jsx, jsxs: jsx }, 'react-native': native,
  'expo-font': { useFonts: () => [true] }, 'expo-status-bar': { StatusBar: 'StatusBar' }, 'expo-crypto': { randomUUID: require('node:crypto').randomUUID },
  'react-native-safe-area-context': { useSafeAreaInsets: () => ({ top: 0, bottom: 0, left: 0, right: 0 }) },
  './ChatHeader': { ChatHeader: 'ChatHeader', ChatIcon: 'ChatIcon' },
  './ChatHomeMenu': { ChatHomeMenu: 'ChatHomeMenu', chatHomeMenuAssets: {} },
  './ChatComposer': { ChatComposer: 'ChatComposer' }, './ChatBottomNavigation': { ChatBottomNavigation: 'ChatBottomNavigation' },
  './ChatConversation': { ChatConversation: 'ChatConversation' },
  './ChatMessage': { AiResponse: 'AiResponse', CitizenMessage: 'CitizenMessage' },
};
const cache = new Map();
function load(name) {
  let file = path.resolve(root, name);
  if (/\.(png|jpg|ttf)$/.test(file)) return 1;
  if (!path.extname(file)) file += fs.existsSync(file + '.ts') ? '.ts' : '.tsx';
  if (cache.has(file)) return cache.get(file).exports;
  const module = { exports: {} }; cache.set(file, module);

  compileFixture(file, ts, id => Object.hasOwn(stubs,id) ? stubs[id] : load(path.resolve(path.dirname(file),id)), module, true);
  return module.exports;
}
function flatten(node, result = []) {
  if (node == null || typeof node === 'boolean') return result;
  if (Array.isArray(node)) { node.forEach(child => flatten(child,result)); return result; }
  if (typeof node !== 'object') { result.push(String(node)); return result; }
  result.push(node);
  if (typeof node.type === 'function') flatten(node.type(node.props),result);
  else flatten(node.props.children,result);
  return result;
}
const { ChatHomeContent } = load('components/ChatHomeContent');
const { ChatError } = load('services/chatApi');
const calls = [];
const props = { mode: 'authenticated', onExit() {}, onSendChat: (text,signal,conversationId,messageId,progress) => new Promise((resolve,reject) => calls.push({ text, signal, conversationId, messageId, progress, resolve, reject })) };
const render = () => { cursor = 0; return flatten(ChatHomeContent(props)); };
const find = (tree,type) => tree.find(node => node.type === type);
const settle = () => new Promise(resolve => setImmediate(resolve));
function sendQuestion(value) { find(render(),'ChatComposer').props.onChange(value); const composer = find(render(),'ChatComposer'); composer.props.onSend(); return composer; }

(async () => {
  let tree = render(); tree.filter(node => node.type === 'Image' && node.props.onLoad).forEach(node => node.props.onLoad());
  tree = render(); assert.ok(find(tree,'ChatComposer'));
  const first = sendQuestion('First native question'); first.props.onSend();
  assert.equal(calls.length,1,'rapid native sends are single-flight');
  assert.equal(find(render(),'ChatConversation').props.pending,true);
  calls[0].resolve({ answer: 'First answer', sources: [], conversationId: '3f2b8c1e-9a4d-4f6b-8c2e-1d7a5b9e0f34' }); await settle();
  tree = render(); let conversation = find(tree,'ChatConversation');
  assert.equal(conversation.props.thread.messages.length,2);
  conversation.props.onRetry(); assert.equal(calls.length,1,'cannot retry a successful turn');
  sendQuestion('Retry native question'); calls[1].reject(new ChatError(503,'Synthetic failure')); await settle();
  conversation = find(render(),'ChatConversation'); assert.equal(conversation.props.canRetry,true);
  conversation.props.onRetry(); conversation.props.onRetry(); assert.equal(calls.length,3); assert.equal(calls[2].messageId,calls[1].messageId,'a retry resends the same message ID');
  assert.equal(find(render(),'ChatConversation').props.thread.messages.length,3,'retry does not append citizen again');
  calls[2].resolve({ answer: 'Recovered answer', sources: [] }); await settle();
  sendQuestion('Invalid native question'); calls[3].reject(new ChatError(400,'Correct this question')); await settle();
  conversation = find(render(),'ChatConversation'); assert.equal(conversation.props.canRetry,false);
  conversation.props.onRetry(); assert.equal(calls.length,4);
  conversation.props.onEdit(); tree = render();
  assert.equal(find(tree,'ChatComposer').props.value,'Invalid native question');
  assert.equal(find(tree,'ChatConversation').props.thread.messages.length,4,'editing removes only the unanswered local citizen turn');
  find(tree,'ChatComposer').props.onSend(); calls[4].resolve({ answer: '', sources: [] }); await settle();
  conversation = find(render(),'ChatConversation'); assert.match(conversation.props.failureMessage,/No answer/);
  assert.equal(conversation.props.thread.messages.filter(m=>m.role==='ai').length,2);
  find(render(),'ChatHeader').props.onNewChat(); tree = render(); assert.equal(find(tree,'ChatConversation'),undefined);
  sendQuestion('Pending native question'); find(render(),'ChatHeader').props.onNewChat();
  assert.equal(calls[5].signal.aborted,true);
  calls[5].resolve({ answer: 'Stale answer', sources: [] }); await settle();
  assert.equal(find(render(),'ChatConversation'),undefined);
  sendQuestion('Fresh native question'); assert.match(calls[6].conversationId,/^[0-9a-f-]{36}$/); assert.notEqual(calls[6].conversationId,calls[5].conversationId);
  calls[6].resolve({answer:'New answer',sources:[]}); await settle();

  // GA-264 partial text stays outside completed messages and is fenced by the active attempt.
  sendQuestion('Streaming native question'); calls[7].progress('English example € partial');
  conversation = find(render(),'ChatConversation');
  assert.equal(conversation.props.partial,'English example € partial');
  assert.equal(conversation.props.thread.messages.filter(m=>m.role==='ai').length,1);
  calls[7].reject(new ChatError(502,'Interrupted')); await settle();
  conversation = find(render(),'ChatConversation'); assert.equal(conversation.props.partial,'English example € partial');
  conversation.props.onEdit(); assert.equal(find(render(),'ChatConversation').props.partial,'');
  find(render(),'ChatComposer').props.onSend(); calls[8].progress('Retry partial');
  calls[8].resolve({answer:'Complete answer',sources:[]}); await settle();
  conversation = find(render(),'ChatConversation'); assert.equal(conversation.props.partial,'');
  assert.equal(conversation.props.thread.messages.filter(m=>m.role==='ai').length,2);
  sendQuestion('Stale stream'); calls[9].progress('Initial partial');
  find(render(),'ChatHeader').props.onNewChat(); calls[9].progress('Late partial');
  calls[9].resolve({answer:'Late final',sources:[]}); await settle();
  assert.equal(find(render(),'ChatConversation'),undefined);

  // GA-265 Stop retains incomplete text, blocks stale replies and retries the same citizen turn.
  sendQuestion('Stop native response'); calls[10].progress('Synthetic partial');
  let stop=find(render(),'ChatComposer').props.onStop; assert.equal(typeof stop,'function');stop();stop();
  conversation=find(render(),'ChatConversation');assert.equal(conversation.props.stopped,true);assert.equal(conversation.props.pending,false);assert.equal(conversation.props.partial,'Synthetic partial');assert.equal(calls[10].signal.aborted,true);
  calls[10].progress('Late partial');calls[10].resolve({answer:'Late final',sources:[]});await settle();
  conversation=find(render(),'ChatConversation');assert.equal(conversation.props.partial,'Synthetic partial');assert.equal(conversation.props.thread.messages.length,1);
  conversation.props.onRetry();conversation.props.onRetry();assert.equal(calls.length,12);assert.equal(find(render(),'ChatConversation').props.thread.messages.length,1);
  find(render(),'ChatComposer').props.onStop();sendQuestion('Question after Stop');assert.equal(calls.length,13);
  calls[12].resolve({answer:'Completed after stop',sources:[]});await settle();
  conversation=find(render(),'ChatConversation');assert.equal(conversation.props.stopped,false);assert.equal(conversation.props.thread.messages.length,3);
  assert.equal(find(render(),'ChatComposer').props.onStop,undefined,'Stop absent after completion');

  // Exercise the actual native scrolling handlers with simulated geometry.
  const { ChatConversation } = load('components/ChatConversation');
  slots = []; let endCalls = 0;
  const follow = {current:{threadId:10,revision:1}};
  let thread = {id:10,title:'Synthetic thread',messages:[{id:1,role:'citizen',text:'Question'}]};
  const scrollRender = () => {cursor=0; return flatten(ChatConversation({thread,pending:false,failed:false,onRetry(){},follow}));};
  tree=scrollRender(); let scroll=find(tree,'ScrollView'); scroll.props.ref.current={scrollToEnd(){endCalls++;}};
  scroll.props.onContentSizeChange(); assert.equal(endCalls,1);
  const event=y=>({nativeEvent:{contentOffset:{y},contentSize:{height:1200},layoutMeasurement:{height:400}}});
  scroll.props.onScroll(event(800)); scroll.props.onScrollBeginDrag(); scroll.props.onScroll(event(0)); scroll.props.onScrollEndDrag();
  thread={...thread,messages:[...thread.messages,{id:2,role:'ai',text:'Later answer'}]};
  tree=scrollRender(); find(tree,'ScrollView').props.onContentSizeChange();
  assert.equal(endCalls,1,'incoming reply must not interrupt manual reading');
  tree=scrollRender(); tree.find(node=>node.props?.accessibilityLabel==='Jump to latest messages').props.onPress();
  assert.equal(endCalls,2);

  const { ChatComposer }=load('components/ChatComposer');
  tree=flatten(ChatComposer({inputRef:{current:null},value:'',onChange(){},onSend(){},onFocus(){},onBlur(){},onLayout(){},onContentSizeChange(){},blocked:false,pending:false,conversation:true,error:'',assets:{plus:1,mic:1,send:1},live:true}));
  assert.equal(tree.find(node=>node.type==='ChatIcon'&&node.props.label==='Send message').props.disabled,true);
  assert.match(find(tree,'TextInput').props.accessibilityHint,/asks GovAI/);
  let stopCount=0;
  tree=flatten(ChatComposer({inputRef:{current:null},value:'',onChange(){},onSend(){},onStop(){stopCount++},onFocus(){},onBlur(){},onLayout(){},onContentSizeChange(){},blocked:false,pending:true,conversation:true,error:'',assets:{plus:1,mic:1,send:1},live:true}));
  const stopTarget=tree.find(node=>node.props?.accessibilityLabel==='Stop response');assert.ok(stopTarget);assert.ok(stopTarget.props.style.minHeight>=48);stopTarget.props.onPress();assert.equal(stopCount,1);
  assert.equal(tree.some(node=>node.props?.label==='Send message'),false);
  const { sendChat }=load('services/chatApi');
  await assert.rejects(sendChat('https://api.example.test','synthetic-access','Question',new AbortController().signal,async()=>Response.json({answer:'  ',sources:[]})),error=>error.status===502&&error.kind==='empty');
  const { responseCopyText }=load('services/messageTemplates');
  const fixture=JSON.parse(fs.readFileSync(path.join(__dirname,'template-contract.fixture.json'),'utf8'));
  const copied=responseCopyText('Summary',fixture.presentation,fixture.sources);
  assert.ok(copied.includes(fixture.presentation.blocks.find(block=>block.type==='procedure').steps[0].detail));
  assert.ok(copied.includes('| --- |')); assert.ok(copied.includes(fixture.sources[0].title));
  assert.equal(responseCopyText('Legacy',{version:99,blocks:[{html:'UNTRUSTED'}]},[]),'Legacy');
  console.log('PASS: native duplicate-send/retry prevention, success/empty/error states, edit failed question, New chat stale replies/ID reset, manual-read scrolling, latest control and authenticated labels. Hook/geometry simulation; no device claim.');
})().catch(error=>{console.error(error);process.exitCode=1;});
