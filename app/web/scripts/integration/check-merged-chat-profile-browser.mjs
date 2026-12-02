import assert from 'node:assert/strict'
import { readFile, mkdir, writeFile } from 'node:fs/promises'
import { openBrowser, origin, frontendFixturePatterns, webRoot } from './browserHarness.mjs'

// Synthetic HTTP fixtures. Exercise the real login/tab ownership and SPA routes.
const fixture=JSON.parse(await readFile(new URL('./template-contract.fixture.json',import.meta.url),'utf8'))
const b=await openBrowser(),{send,evaluate,until,go,fill}=b
const errors=[],calls=[]
let authenticated=false,saves=0
let profile={full_name:'Synthetic Citizen',nic:'991234567V',mobile_number:'+94771234567',email:null,name_si:'',name_ta:'',date_of_birth:'',gender:'male',address:{line1:'',line2:'',city:''},revision:0,has_photo:false,photo_url:null}
const folder=webRoot+'node_modules/.tmp/pr64';await mkdir(folder,{recursive:true})
b.socket.addEventListener('message',({data})=>{
 const event=JSON.parse(data);if(event.method!=='Fetch.requestPaused'||!event.params.request.url.startsWith('https://localhost:5001/'))return
 void(async()=>{
  const {requestId,request}=event.params,path=new URL(request.url).pathname
  let status=200,body={};calls.push(path)
  if(request.method==='OPTIONS')status=204
  else if(path.endsWith('/login')){authenticated=true;body={csrf_token:'A'.repeat(43)}}
  else if(path.endsWith('/csrf')){status=authenticated?200:401;body={csrf_token:'A'.repeat(43)}}
  else if(path.endsWith('/session')){status=authenticated?200:401;body={subject:'synthetic-owner',expires_at:new Date(Date.now()+3600000).toISOString(),idle_expires_at:new Date(Date.now()+900000).toISOString()}}
  else if(path.endsWith('/refresh')||path.endsWith('/activity'))status=authenticated?204:401
  else if(path.endsWith('/logout')){authenticated=false;status=204}
  else if(path.endsWith('/profile')){
   assert.equal(request.headers['X-CSRF-Token']??request.headers['x-csrf-token'],'A'.repeat(43))
   if(request.method==='PUT'){
    const fields=JSON.parse(request.postData)
    assert.equal(fields.full_name,undefined);assert.equal(fields.subject,undefined);assert.equal(fields.nic,undefined)
    profile={...profile,...fields,revision:profile.revision+1};saves++
   }
   body=profile
  }
  else if(path.endsWith('/chat'))body=fixture
  else status=404
  await send('Fetch.fulfillRequest',{requestId,responseCode:status,responseHeaders:[{name:'Content-Type',value:'application/json'},{name:'Access-Control-Allow-Origin',value:origin},{name:'Access-Control-Allow-Credentials',value:'true'},{name:'Access-Control-Allow-Headers',value:'Content-Type, X-GovAI-Web, X-CSRF-Token'},{name:'Access-Control-Allow-Methods',value:'GET, POST, PUT, OPTIONS'}],body:status===204?'':Buffer.from(JSON.stringify(body)).toString('base64')})
 })().catch(e=>errors.push(e.message))
})
async function route(path){await evaluate(`history.pushState({},'',${JSON.stringify(path)});dispatchEvent(new PopStateEvent('popstate'))`)}
async function shot(name){const s=await send('Page.captureScreenshot',{format:'png'});await writeFile(`${folder}/${name}.png`,Buffer.from(s.data,'base64'))}
try{
 await send('Fetch.enable',{patterns:[...frontendFixturePatterns,{urlPattern:'https://localhost:5001/*'}]})
 await send('Emulation.setDeviceMetricsOverride',{width:1440,height:1000,deviceScaleFactor:1,mobile:false})
 await go('/login');await fill('identifier','synthetic@example.test');await fill('password','synthetic-password')
 await evaluate('document.querySelector("form").requestSubmit()');await until('location.pathname==="/app/home"','login')
 await route('/app/profile');await until('Boolean(document.getElementById("profile-full-name"))','profile')
 assert.equal(await evaluate('["profile-full-name","profile-nic","profile-mobile"].every(id=>document.getElementById(id).readOnly)'),true)
 await fill('profile-address-1','Synthetic street');await evaluate('document.querySelector(".profile-panel form, .profile-content form, .profile-card form, form").requestSubmit()')
 await until('document.body.innerText.includes("saved")','profile saved');assert.equal(saves,1)
 await route('/app/notifications');await until('document.body.innerText.includes("Notifications")','notifications')
 await route('/app/notifications/settings');await until('document.body.innerText.includes("Notification settings")','notification settings')
 await route('/app/chat');await until('Boolean(document.getElementById("chat-message"))','chat')
 await fill('chat-message','Synthetic question');await evaluate('document.querySelector(".chat-composer").requestSubmit()')
 await until('document.querySelectorAll(".chat-message.ai").length===1','JSON fallback answer')
 assert.ok(await evaluate('document.querySelectorAll(".template-card").length')>0)
 assert.equal(await evaluate('document.querySelectorAll(".demo-banner,#preview-result").length'),0)
 for(const width of [1440,390]){
  await send('Emulation.setDeviceMetricsOverride',{width,height:900,deviceScaleFactor:1,mobile:false})
  assert.equal(await evaluate('document.documentElement.scrollWidth<=innerWidth'),true)
  const controls=await evaluate('[...document.querySelectorAll(".template-table-scroll .scroll-region-control")].map(b=>b.textContent.trim())')
  assert.deepEqual(controls,['Scroll table left','Scroll table right'])
  await evaluate('document.querySelector(".template-table-scroll .scroll-region-control").focus()')
  assert.equal(await evaluate('document.activeElement.textContent.trim()'),'Scroll table left')
  assert.equal(await evaluate('getComputedStyle(document.activeElement).clipPath'),'none','keyboard scroll action becomes visible')
  await evaluate('document.activeElement.blur()')
  await shot(`merged-chat-${width}`)
 }
 await go('/preview/templates');await until('Boolean(document.querySelector(".template-gallery-count"))','gallery')
 for(let i=0;i<8;i++){
  await evaluate(`(()=>{const s=document.querySelector('select');s.value='${i}';s.dispatchEvent(new Event('change',{bubbles:true}))})()`)
  await until(`document.querySelector('.template-gallery-count')?.textContent==='${i+1}/8'`,'gallery variant')
 }
 assert.equal(b.exceptions.length,0);assert.deepEqual(errors,[])
 console.log('PASS: real login/tab ownership, profile read-only fields and CSRF save, notification routes, structured JSON fallback, desktop/390px chat, all eight gallery variants without context crashes. Synthetic APIs only.')
}finally{await b.close()}
