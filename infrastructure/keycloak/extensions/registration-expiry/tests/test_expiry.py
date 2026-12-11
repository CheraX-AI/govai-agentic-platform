# Isolated test only: GOVAI_EXPIRY_TEST_DIR supplies synthetic bootstrap settings and the test CA.
# Start the version-pinned helper/mailbox on loopback test ports; no live realms are accepted.
import os,subprocess,json,ssl,urllib.request,urllib.error,urllib.parse,time,uuid,re,html,http.cookiejar,concurrent.futures,threading
from pathlib import Path
base='https://localhost:49543'
folder=Path(os.environ['GOVAI_EXPIRY_TEST_DIR']).resolve()
repo=Path(__file__).resolve().parents[5]
context=ssl.create_default_context(cafile=str(folder/'cert.pem'))
settings=dict(line.split('=',1) for line in (folder/'bootstrap.env').read_text().splitlines() if '=' in line)
class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*args):return None

def transport(jar=None):
    handlers=[urllib.request.ProxyHandler({}),urllib.request.HTTPSHandler(context=context),NoRedirect()]
    if jar is not None:handlers.append(urllib.request.HTTPCookieProcessor(jar))
    return urllib.request.build_opener(*handlers)

def call(path,method='GET',data=None,token=None,form=False,client=None):
    body=(urllib.parse.urlencode(data).encode() if form else json.dumps(data).encode()) if data is not None else None
    headers={}
    if body is not None:headers['Content-Type']='application/x-www-form-urlencoded' if form else 'application/json'
    if token:headers['Authorization']='Bearer '+token
    endpoint=(path if path.startswith('http') else base+path).replace('https://localhost:49543','https://127.0.0.1:49543')
    if endpoint.startswith('https://127.0.0.1:49543'):headers['Host']='localhost:49543'
    request=urllib.request.Request(endpoint,data=body,headers=headers,method=method)
    try:
        response=(client or transport()).open(request,timeout=15)
    except urllib.error.HTTPError as error:response=error
    with response:
        raw=response.read().decode();status=response.status;heads=dict(response.headers)
    try:parsed=json.loads(raw) if raw else None
    except json.JSONDecodeError:parsed=raw
    return status,heads,parsed

def must(path,status,method='GET',data=None,token=None):
    actual,heads,result=call(path,method,data,token)
    assert actual==status, 'Unexpected test response '+str(actual)+' expected '+str(status)+' on '+path.split('?')[0]
    return result,heads

status,_,token=call('/realms/master/protocol/openid-connect/token','POST',{'grant_type':'password','client_id':'admin-cli','username':settings['KC_BOOTSTRAP_ADMIN_USERNAME'],'password':settings['KC_BOOTSTRAP_ADMIN_PASSWORD']},form=True)
assert status==200,'Synthetic admin login failed'
access=token['access_token']
realm='govai-expiry-atomic-'+uuid.uuid4().hex[:10]
prefix='/admin/realms/'+realm
ext='/realms/'+realm+'/govai-registration-expiry'
now=int(time.time()*1000)
cases=['expired','verified','young','outside','wrong-marker','backend-cleanup']+['race-'+str(i) for i in range(12)]
subjects={name:str(uuid.uuid4()) for name in cases}
users=[{'id':subjects[name],'username':name,'email':name+'@example.test','firstName':'Synthetic','lastName':'Test','enabled':True,'emailVerified':name=='verified','createdTimestamp':now if name=='young' else now-20*60*1000,'groups':['/outside' if name=='outside' else '/expiry-test'],'attributes':{'govai_registration_operation':['another-marker' if name=='wrong-marker' else name]}} for name in cases]
attrs={'govai.expiry.client-id':'expiry-service','govai.expiry.group-path':'/expiry-test','govai.registration-url':'https://localhost:5173/register?reason=expired'}
must('/admin/realms',201,'POST',{'realm':realm,'enabled':True,'adminPermissionsEnabled':True,'accessTokenLifespan':1800,'loginTheme':'govai-registration','attributes':attrs,'smtpServer':{'host':'127.0.0.1','port':'1025','from':'noreply@example.test','auth':'false','ssl':'false','starttls':'false'},'groups':[{'name':'expiry-test'},{'name':'outside'}],'users':users},access)
try:
    profile,_=must(prefix+'/users/profile',200,token=access)
    profile['attributes'].append({'name':'govai_registration_operation','multivalued':False,'permissions':{'view':['admin'],'edit':['admin']}})
    must(prefix+'/users/profile',200,'PUT',profile,access)
    clientsecret=uuid.uuid4().hex+uuid.uuid4().hex
    _,heads=must(prefix+'/clients',201,'POST',{'clientId':'expiry-service','protocol':'openid-connect','enabled':True,'publicClient':False,'serviceAccountsEnabled':True,'standardFlowEnabled':False,'directAccessGrantsEnabled':False,'secret':clientsecret},access)
    clientid=next(v for k,v in heads.items() if k.lower()=='location').rsplit('/',1)[1]
    principal,_=must(prefix+'/clients/'+clientid+'/service-account-user',200,token=access)
    groups,_=must(prefix+'/groups',200,token=access);groupid=next(g['id'] for g in groups if g['name']=='expiry-test')
    clients,_=must(prefix+'/clients?clientId=admin-permissions',200,token=access)
    policies=prefix+'/clients/'+clients[0]['id']+'/authz/resource-server'
    policy,_=must(policies+'/policy/user',201,'POST',{'name':'expiry-principal','type':'user','logic':'POSITIVE','users':[principal['id']]},access)
    must(policies+'/permission/scope',201,'POST',{'name':'expiry-group','type':'scope','resourceType':'Groups','resources':[groupid],'scopes':['view-members','manage-members','manage-membership'],'policies':[policy['id']],'decisionStrategy':'UNANIMOUS'},access)
    management,_=must(prefix+'/clients?clientId=realm-management',200,token=access)
    management=management[0]['id']
    queryrole,_=must(prefix+'/clients/'+management+'/roles/query-users',200,token=access)
    must(prefix+'/users/'+principal['id']+'/role-mappings/clients/'+management,204,'POST',[queryrole],access)
    status,_,service=call('/realms/'+realm+'/protocol/openid-connect/token','POST',{'grant_type':'client_credentials','client_id':'expiry-service','client_secret':clientsecret},form=True)
    assert status==200
    service=service['access_token']
    capability,_=must(ext,200,token=service)
    assert capability=={'protocol':'govai-registration-expiry-v1','transactional':True}
    print('PASS: authenticated versioned capability and group-scoped service client')
    assert call(ext)[0]==401
    assert call(ext,token=access)[0] in (401,403)
    print('PASS: anonymous and unrelated admin tokens rejected')
    invalid_attrs=dict(attrs);invalid_attrs['govai.registration-url']='javascript:invalid'
    must(prefix,204,'PUT',{'attributes':invalid_attrs},access)
    assert call(ext,token=service)[0]==404,'Unsafe recovery URL enabled deletion'
    must(prefix,204,'PUT',{'attributes':attrs},access)
    subject=subjects['young']
    for payload in [{'operation_id':'young','extra':'invalid'},{'operation_id':'x'*2048}]:
        assert call(ext+'/users/'+subject+'/expire','POST',payload,service)[0]==400,'Invalid internal body accepted'
    print('PASS: recovery URL and bounded request validation')
    def expire(name,operation=None):return call(ext+'/users/'+subjects[name]+'/expire','POST',{'operation_id':operation or name},service)
    for name,expected in [('verified','verified'),('young','not_due')]:
        result,_,body=expire(name);assert result==200 and body['status']==expected,(name,result)
        assert call(prefix+'/users/'+subjects[name],token=access)[0]==200
    assert expire('outside')[0]==403
    assert expire('wrong-marker')[0]==403
    print('PASS: verified, young, unowned-marker and outside-group accounts preserved')
    must(prefix+'/clients',201,'POST',{'clientId':'expiry-verification','protocol':'openid-connect','enabled':True,'publicClient':True,'standardFlowEnabled':True,'directAccessGrantsEnabled':False,'redirectUris':['https://localhost:5173/login']},access)
    def verification(name):
        query=urllib.parse.urlencode({'client_id':'expiry-verification','redirect_uri':'https://localhost:5173/login','lifespan':'900'})
        must(prefix+'/users/'+subjects[name]+'/send-verify-email?'+query,204,'PUT',token=access)
        for attempt in range(10):
            inbox,_,messages=call('http://127.0.0.1:49545/api/v1/messages')
            for message in messages.get('messages',messages.get('Messages',[])):
                recipients=message.get('To',message.get('to',[]))
                if any(to.get('Address',to.get('address'))==name+'@example.test' for to in recipients):
                    mid=message.get('ID',message.get('id'))
                    _,_,mail=call('http://127.0.0.1:49545/api/v1/message/'+mid)
                    text=html.unescape(mail.get('Text','')+'\n'+mail.get('HTML',''))
                    links=re.findall(r'https://localhost:49543/[^\s<>"\']+',text)
                    for link in links:
                        if '/login-actions/action-token?' in link:return link
            time.sleep(0.3)
        raise AssertionError('Synthetic verification message missing')
    oldlink=verification('expired')
    code,_,body=expire('expired');assert code==200 and body['status']=='deleted',(code,body)
    assert call(prefix+'/users/'+subjects['expired'],token=access)[0]==404
    code,_,page=call(oldlink,client=transport(http.cookiejar.CookieJar()))
    assert isinstance(page,str) and 'govai-register-again' in page and 'reason=expired' in html.unescape(page),'Expired-link recovery theme missing'
    (folder/'expired-link-page.html').write_text(page,encoding='utf-8')
    print('PASS: exact expired user removed; old email link shows register-again notification')
    outcomes=[]
    for name in [n for n in cases if n.startswith('race-')]:
        link=verification(name)
        browser=transport(http.cookiejar.CookieJar())
        code,_,page=call(link,client=browser)
        assert code==200 and isinstance(page,str)
        candidates=[html.unescape(h) for h in re.findall(r'href="([^"]+)"',page)]
        confirm=next((h for h in candidates if h.startswith(base+'/realms/'+realm+'/login-actions/action-token?') and h!=link),None)
        assert confirm,'Verification confirmation link missing'
        barrier=threading.Barrier(2)
        def verify():barrier.wait();return call(confirm,client=browser)
        def cleanup():barrier.wait();return expire(name)
        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
            v=pool.submit(verify);d=pool.submit(cleanup);verification_result=v.result();deletion_result=d.result()
        current,_,user=call(prefix+'/users/'+subjects[name],token=access)
        dc,_,dr=deletion_result
        if current==200:
            assert user['emailVerified'] is True,'Surviving race account not verified'
            assert dc==200 and dr['status']=='verified',(dc,dr)
            outcomes.append('verified')
        else:
            assert current==404 and dc==200 and dr['status']=='deleted',(current,dc,dr)
            visible=html.unescape(re.sub('<[^>]+>',' ',verification_result[2] if isinstance(verification_result[2],str) else ''))
            assert 'email address has been verified' not in visible.lower(),'Verification success shown after deletion won'
            outcomes.append('expired')
    fixture=folder/'go-fixture.json'
    fixture.write_text(json.dumps({'BaseURL':base,'Realm':realm,'ClientID':'expiry-service','ClientSecret':clientsecret,'CAFile':str(folder/'cert.pem'),'Subject':subjects['backend-cleanup']}))
    try:
        env=dict(os.environ,GOVAI_EXPIRY_LIVE_FIXTURE=str(fixture),GOVAI_DB_TEST='1',GOCACHE=str(folder/'go-cache'))
        subprocess.run(['go','test','./internal/external/postgres','-run','^TestRegistrationExpiryProviderLive$','-v','-count=1','-timeout','90s'],cwd=repo/'backend/services/auth-service',env=env,check=True)
    finally:fixture.unlink(missing_ok=True)
    report={'cases':len(outcomes),'verified_won':outcomes.count('verified'),'deletion_won':outcomes.count('expired'),'unsafe_success_after_deletion':False}
    (folder/'atomic-result.json').write_text(json.dumps(report,indent=2))
    print('PASS: real email verification vs transactional expiry races',json.dumps(report))
finally:
    assert realm.startswith('govai-expiry-atomic-')
    must(prefix,204,'DELETE',token=access)
    print('Disposable test realm removed.')
