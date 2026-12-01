const assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path'),ts=require('typescript');
const root=path.resolve(__dirname,'../..');global.__DEV__=false;
global.requestAnimationFrame=()=>0;global.cancelAnimationFrame=()=>{};
let slots=[],cursor=0;const hooks={useState(initial){const i=cursor++;if(!(i in slots))slots[i]=typeof initial==='function'?initial():initial;return[slots[i],v=>slots[i]=typeof v==='function'?v(slots[i]):v]},useRef(initial){const i=cursor++;return slots[i]??={current:initial}},useEffect(){cursor++}};
const jsx=(type,props)=>({type,props:props||{}});
const native=Object.fromEntries(['Text','View','Image','Pressable','ScrollView','TextInput'].map(n=>[n,n]));
Object.assign(native,{StyleSheet:{create:x=>x,absoluteFill:{}},Keyboard:{dismiss(){},metrics(){return null},isVisible(){return false}},useWindowDimensions:()=>({width:390,height:600,fontScale:1})});
let registered=0,recovered=0,receipt;
const stubs={react:hooks,'react/jsx-runtime':{jsx,jsxs:jsx},'react-native':native,'expo-status-bar':{StatusBar:'StatusBar'},'expo-crypto':{randomUUID:()=> '12345678-1234-4234-8234-123456789abc'},'../components/Screen':{Screen:'Screen'},'./LoginScreen':{loginAssets:{}},'../services/apiConfig':{loadMobileApiConfig:()=>({authBaseUrl:'https://api.example.test'})},'../services/registrationApi':{registerCitizen:async()=>{registered++}},'../services/recoveryApi':{requestRecovery:async()=>{recovered++;return{status:'received'}}}};
const cache=new Map();
function load(file){if(!path.extname(file))file+=fs.existsSync(file+'.ts')?'.ts':'.tsx';if(/\.(png|jpg|ttf)$/.test(file))return 1;if(cache.has(file))return cache.get(file).exports;const m={exports:{}};cache.set(file,m);const code=ts.transpileModule(fs.readFileSync(file,'utf8'),{compilerOptions:{module:ts.ModuleKind.CommonJS,target:ts.ScriptTarget.ES2022,jsx:ts.JsxEmit.ReactJSX}}).outputText;new Function('require','module','exports',code)(n=>stubs[n]||load(path.resolve(path.dirname(file),n)),m,m.exports);return m.exports}
function flat(node,out=[]){if(node==null||typeof node==='boolean')return out;if(Array.isArray(node)){node.forEach(n=>flat(n,out));return out}if(typeof node!=='object'){out.push(String(node));return out}out.push(node);flat(node.props.children,out);return out}
const settle=()=>new Promise(r=>setImmediate(r));
(async()=>{
 const {RegisterScreen}=load(path.join(root,'pages/RegisterScreen'));
 const renderRegister=()=>{cursor=0;return flat(RegisterScreen({onLogin(){}}))};
 let tree=renderRegister();assert.equal(tree.some(n=>n.props?.accessibilityRole==='checkbox'),false);
 const values=['Synthetic Citizen','991234567V','synthetic@example.test','+94771234567','abcdefgh','abcdefgh'];
 tree.filter(n=>n.type==='TextInput').forEach((input,index)=>input.props.onChangeText(values[index]));
 tree=renderRegister();tree.find(n=>n.props?.accessibilityLabel==='Sign up').props.onPress();await settle();assert.equal(registered,1,'real form is not gated by removed demo agreement');
 slots=[];
 const {ForgotPasswordScreen}=load(path.join(root,'pages/ForgotPasswordScreen'));
 const renderRecovery=()=>{cursor=0;return flat(ForgotPasswordScreen({onLogin(){},onRecoveryRequested:r=>receipt=r}))};
 tree=renderRecovery();assert.equal(tree.some(n=>n.props?.accessibilityRole==='checkbox'),false);
 tree.find(n=>n.type==='TextInput').props.onChangeText('991234567V');tree=renderRecovery();tree.find(n=>n.props?.accessibilityLabel==='Continue').props.onPress();await settle();assert.equal(recovered,1);assert.ok(receipt);
 const {ChatHeader}=load(path.join(root,'components/ChatHeader'));tree=flat(ChatHeader({title:'Your conversation',live:true,onBack(){},onNewChat(){},onMenu(){},menuRef:{current:null},ready:true,menuVisible:false,menuAsset:1,notificationAsset:1}));
 assert.ok(tree.includes('GovAI assistant'));assert.equal(tree.includes('Local mock assistant'),false);
 console.log('PASS: native registration/recovery submit without simulated agreement/robot gates; authenticated chat header says GovAI assistant. Component simulation; no device layout claim.');
})().catch(e=>{console.error(e);process.exitCode=1});
