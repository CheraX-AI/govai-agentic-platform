import assert from 'node:assert/strict'
import { mkdir,writeFile } from 'node:fs/promises'
import { openBrowser,origin,frontendFixturePatterns,webRoot } from './browserHarness.mjs'
const b=await openBrowser(),{send,evaluate,until,go,fill}=b
const folder=webRoot+'node_modules/.tmp/product-ui';await mkdir(folder,{recursive:true})
let authenticated=false,registrationStatus=202,registrationCalls=0,recoveryCalls=0,chatCalls=0
const errors=[]
b.socket.addEventListener('message',({data})=>{
 const event=JSON.parse(data);if(event.method!=='Fetch.requestPaused'||!event.params.request.url.startsWith('https://localhost:5001/'))return
 void(async()=>{
  const {requestId,request}=event.params,path=new URL(request.url).pathname;let status=200,body={}
  if(request.method==='OPTIONS')status=204
  else if(path.endsWith('/session')){status=authenticated?200:401;body={subject:'synthetic-owner'}}
  else if(path.endsWith('/csrf'))body={csrf_token:'A'.repeat(43)}
  else if(path.endsWith('/refresh'))status=authenticated?204:401
  else if(path.endsWith('/login')){authenticated=true;status=204}
  else if(path.endsWith('/registrations')){registrationCalls++;status=registrationStatus;body={status:'received'}}
  else if(path.endsWith('/forgot-password')){recoveryCalls++;status=202;body={status:'received',masked_email:'te***@example.test'}}
  else if(path.endsWith('/reset-password'))status=204
  else if(path.endsWith('/chat')){chatCalls++;body={answer:'Synthetic UI test response',sources:[]}}
  else status=404
  await send('Fetch.fulfillRequest',{requestId,responseCode:status,responseHeaders:[{name:'Content-Type',value:'application/json'},{name:'Access-Control-Allow-Origin',value:origin},{name:'Access-Control-Allow-Credentials',value:'true'},{name:'Access-Control-Allow-Headers',value:'Content-Type, Idempotency-Key, X-GovAI-Web, X-CSRF-Token'},{name:'Access-Control-Allow-Methods',value:'GET, POST, OPTIONS'}],body:status===204?'':Buffer.from(JSON.stringify(body)).toString('base64')})
 })().catch(e=>errors.push(e.message))
})
async function clean(){
 assert.equal(await evaluate('document.querySelectorAll(".demo-banner,.development-preview-notice,#register-terms").length'),0)
 assert.equal(await evaluate('/University prototype|University project|demo only|Mailpit|Additional slides unavailable|Help is unavailable|managed by Keycloak/.test(document.body.innerText)'),false)
 assert.equal(await evaluate('document.documentElement.scrollWidth<=innerWidth'),true)
}
async function shot(name){const result=await send('Page.captureScreenshot',{format:'png'});await writeFile(`${folder}/${name}.png`,Buffer.from(result.data,'base64'))}
try{
 await send('Fetch.enable',{patterns:[...frontendFixturePatterns,{urlPattern:'https://localhost:5001/*'}]})
 for(const [width,height] of [[1440,900],[390,600]]){
  await send('Emulation.setDeviceMetricsOverride',{width,height,deviceScaleFactor:1,mobile:false})
  for(const path of ['/login','/register','/forgot-password','/check-email','/reset-password']){await go(path);await clean();if(path==='/login'||path==='/register')await shot(`${path.slice(1)}-${width}`)}
 }
 await go('/register')
 const values={fullName:'Synthetic Citizen',nic:'991234567V',phone:'+94771234567',email:'synthetic@example.test',password:'abcdefgh',confirmation:'abcdefgh'}
 for(const [field,value] of Object.entries(values))await fill('register-'+field,value)
 await evaluate('document.querySelector("form").requestSubmit()');await until('document.body.innerText.includes("Request received")','registration without demo consent')
 assert.equal(registrationCalls,1);await clean()
 await go('/forgot-password');await evaluate('document.getElementById("recovery-email").click()');await fill('recovery-nic','991234567V');await evaluate('document.querySelector("form").requestSubmit()')
 await until('location.pathname==="/check-email"','recovery without fake robot gate');assert.equal(recoveryCalls,1);await clean()
 await go('/reset-password#token='+'A'.repeat(43));await until('Boolean(document.getElementById("reset-password"))','reset link')
 await clean()
 await go('/preview/chat');await until('location.pathname==="/login"','default preview uses protected normal flow');await clean()
 authenticated=true
 await go('/preview/chat');await until('location.pathname==="/app/chat"&&Boolean(document.getElementById("chat-message"))','authenticated normal chat')
 await clean();assert.equal(await evaluate('Boolean(document.getElementById("preview-result"))'),false)
 await shot('actual-chat-390')
 await evaluate('(()=>{const t=document.getElementById("chat-message");Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype,"value").set.call(t,"Synthetic question");t.dispatchEvent(new Event("input",{bubbles:true}))})()')
 await evaluate('document.querySelector(".chat-composer").requestSubmit()');await until('document.querySelectorAll(".chat-message.ai").length===1','normal chat response');assert.equal(chatCalls,1)
 assert.equal(b.exceptions.length,0);assert.deepEqual(errors,[])
 console.log('PASS: clean auth screens at desktop/390px, registration/recovery submissions without demo gates, valid reset screen, normal chat redirect/authentication and no test controls in actual chat. Synthetic API fixtures only.')
}finally{await b.close()}
