"""Real Go Handler + native JMAP/DAV fixture; no live mailbox or production key.

All published operations receive explicit successful/claim-conflict examples,
all registered Schemathesis checks, generated schema-negative requests, and
stateful mail/calendar/admin/provision plan→apply→replay checks. This does not
attest customer OAuth, PG journal or deployed Stalwart provider acceptance.
"""
from pathlib import Path
import json,os,subprocess,tempfile,time
import schemathesis
from hypothesis import given,settings,HealthCheck,strategies as st
from datetime import datetime,timedelta,timezone
import copy
ROOT=Path(__file__).resolve().parents[4]
SPEC=ROOT/'api/product/stalwart/openapi.json'
SCHEMA=schemathesis.openapi.from_path(SPEC)
CHECKS=schemathesis.checks.CHECKS.get_all()
AUTH={'Authorization':'Bearer fixture-caller'}

def main():
 with tempfile.TemporaryDirectory(prefix='8i-stalwart-contract-') as temp:
  ready=Path(temp)/'ready.json';log=open(Path(temp)/'fixture.log','w+')
  process=subprocess.Popen(['go','test','-run','^TestContractFixtureProcess$','-count=1','-timeout','15m'],cwd=ROOT/'runtime/stalwart-adapter',env={**os.environ,'STALWART_FIXTURE_READY':str(ready)},stdout=log,stderr=subprocess.STDOUT,start_new_session=True)
  try:
   for _ in range(600):
    if ready.exists():break
    if process.poll() is not None:log.seek(0);raise RuntimeError(log.read())
    time.sleep(.1)
   else:raise RuntimeError('native fixture did not start')
   url=json.loads(ready.read_text())['url'];SCHEMA.config.update(base_url=url);operations=[]
   def call(path,body,expected=200):
    op=SCHEMA[path]['POST'];case=op.Case(body=body)
    response=case.call(base_url=url,headers=AUTH)
    case.validate_response(response,checks=CHECKS,headers=AUTH,transport_kwargs={"base_url":url})
    assert response.status_code==expected,(path,response.status_code,response.text)
    assert 'native-fixture-secret' not in response.text
    operations.append(path);return response.json()
   base={'connectionRef':'connection://own'}
   cases={
    '/v1/mail/query':{**base,'text':'fixture','position':0,'limit':10},
    '/v1/mail/read':{**base,'id':'email'},'/v1/mail/mailboxes':base,
    '/v1/calendar/query':{**base,'after':'2026-12-01T00:00:00Z','before':'2026-12-02T00:00:00Z','timeZone':'Etc/UTC','position':0,'limit':10},
    '/v1/calendar/read':{**base,'id':'event','timeZone':'Etc/UTC'},'/v1/calendar/calendars':base,
    '/v1/contacts/query':{**base,'text':'fixture','position':0,'limit':10},'/v1/contacts/read':{**base,'id':'contact'},'/v1/contacts/addressbooks':base,
    '/v1/files/list':{**base,'href':'/dav/file/alice/'},'/v1/files/read':{**base,'href':'/dav/file/alice/readme.txt'},
    '/v1/admin/accounts/query':{**base,'domainId':'domain','position':0,'limit':10},
    '/v1/admin/read':{**base,'object':'Account','id':'account'},
   }
   for path,body in cases.items():call(path,body)
   plans={
    'mail/send':{**base,'mail':{'from':'alice@example.test','to':[{'email':'bob@example.test'}],'subject':'fixture','text':'native protocol fixture'}},
    'calendar/subscribe':{**base,'id':'calendar'},
    'contacts/write':{**base,'name':'Fixture','email':'biz@example.test','collection':'contacts'},
    'calendar/respond':{**base,'id':'event','response':'accepted'},
    'admin/update':{**base,'object':'Account','id':'account','patch':{'description':'updated fixture'}},
    'admin/provision':{**base,'domainId':'domain','name':'fixture-new','description':'isolated fixture'},
   }
   for name,body in plans.items():
    plan=call('/v1/'+name+'/plan',body)
    apply={**base,'planHash':plan['planHash'],'idempotencyKey':'stateful-'+name}
    result=call('/v1/'+name+'/apply',apply)
    if name=='mail/send':assert result['deliveryVerified'] is False and result['status']=='submitted'
    call('/v1/'+name+'/apply',apply,409)
   assert set(operations)==set(json.loads(SPEC.read_text())['paths']),('missing operations',set(json.loads(SPEC.read_text())['paths'])-set(operations))
   # Positive bodies are drawn from the actual native domains: authorized
   # sender/domain/file-root, paired calendar window, bounded Unicode text and
   # true fresh plan receipts. These constraints are construction strategies,
   # never before_call repairs or disabled response checks.
   @st.composite
   def body_for(draw,path):
    if path in cases:body=copy.deepcopy(cases[path])
    elif path.endswith('/plan'):body=copy.deepcopy(plans[path.removeprefix('/v1/').removesuffix('/plan')])
    else:body={**base,'planHash':'0'*64,'idempotencyKey':'generated-claim'}
    short=st.text(st.characters(blacklist_categories=('Cs',)),max_size=100)
    if 'text' in body:body['text']=draw(short)
    if 'position' in body:body['position']=draw(st.integers(min_value=0,max_value=100000));body['limit']=draw(st.integers(min_value=1,max_value=50))
    if path=='/v1/calendar/query':
     start=datetime(2020,1,1,tzinfo=timezone.utc)+timedelta(days=draw(st.integers(min_value=0,max_value=7000)))
     body['after']=start.isoformat();body['before']=(start+timedelta(hours=draw(st.integers(min_value=1,max_value=744)))).isoformat();body['timeZone']=draw(st.sampled_from(['Etc/UTC','Europe/Berlin','Asia/Shanghai']))
    if path=='/v1/calendar/read':body['timeZone']=draw(st.sampled_from(['Etc/UTC','Europe/Berlin','Asia/Shanghai']))
    if 'response' in body:body['response']=draw(st.sampled_from(['accepted','declined','tentative']))
    if 'mail' in body:
     body['mail']['text']=draw(short)
     body['mail']['subject']=draw(st.text(alphabet='abcXYZ界😀 123',max_size=100))
     local=draw(st.text(alphabet='abcdefghijklmnopqrstuvwxyz0123456789',min_size=1,max_size=30));body['mail']['to']=[{'email':local+'@example.test'}]
    if 'patch' in body:body['patch']={'description':draw(st.text(alphabet='abcXYZ界😀 123',max_size=100))}
    if 'description' in body:body['description']=draw(st.text(alphabet='abcXYZ界😀 123',max_size=100))
    if 'name' in body:body['name']=draw(st.text(alphabet='abcdefghijklmnopqrstuvwxyz0123456789',min_size=1,max_size=30))
    return body
   positive_count=0
   for path in json.loads(SPEC.read_text())['paths']:
    operation=SCHEMA[path]['POST']
    @settings(max_examples=10,deadline=None,suppress_health_check=[HealthCheck.too_slow,HealthCheck.filter_too_much])
    @given(data=st.data(),body=body_for(path))
    def positive(data,body):
     nonlocal positive_count
     if path.endswith('/apply'):
      name=path.removeprefix('/v1/').removesuffix('/apply');fresh=call('/v1/'+name+'/plan',plans[name]);body['planHash']=fresh['planHash']
     # Build actual Schemathesis positive Case metadata for each generated body.
     case=data.draw(operation.as_strategy(generation_mode=schemathesis.GenerationMode.POSITIVE,body=body))
     response=case.call(base_url=url,headers=AUTH)
     case.validate_response(response,checks=CHECKS,headers=AUTH,transport_kwargs={'base_url':url})
     assert response.status_code==200,(path,response.status_code,response.text)
     positive_count+=1
    positive()
   negative_count=0
   for path in json.loads(SPEC.read_text())['paths']:
    operation=SCHEMA[path]['POST']
    @settings(max_examples=15,deadline=None,suppress_health_check=[HealthCheck.too_slow,HealthCheck.filter_too_much])
    @given(operation.as_strategy(generation_mode=schemathesis.GenerationMode.NEGATIVE))
    def negative(case):
     nonlocal negative_count
     headers={**AUTH,**(case.headers or {})}
     response=case.call(base_url=url,headers=headers)
     case.validate_response(response,checks=CHECKS,headers=headers,transport_kwargs={"base_url":url})
     assert response.status_code in (400,403,409,415), (path,response.status_code,str(case.body)[:1000],str(case.query)[:500],str(case.headers)[:500],response.text)
     negative_count+=1
    negative()
   print(json.dumps({'operations':len(set(operations)),'deterministicCalls':len(operations),'generatedNegativeCases':negative_count,'generatedPositiveCases':positive_count,'checks':schemathesis.checks.CHECKS.get_all_names(),'nativeProtocols':['JMAP','DAV'],'statefulPlanApplyReplay':['mail','calendar','contacts-write','calendar-subscribe','admin-update','admin-provision'],'productionAcceptance':False}))
  finally:
   import signal
   if process.poll() is None:
    os.killpg(process.pid,signal.SIGTERM)
    try:process.wait(timeout=10)
    except subprocess.TimeoutExpired:os.killpg(process.pid,signal.SIGKILL);process.wait(timeout=10)
   log.close()
if __name__=='__main__':main()
