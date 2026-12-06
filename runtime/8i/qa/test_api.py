"""Actual independent Go runtime + disposable PostgreSQL; no production URLs."""
import json, os, subprocess, time
from pathlib import Path
import pytest, requests, schemathesis
from hypothesis import settings, Phase
from schemathesis.generation.modes import GenerationMode
ROOT=Path(__file__).resolve().parents[1]
DOC=json.loads((ROOT/'openapi.json').read_text())
SCHEMA=schemathesis.openapi.from_dict(DOC)
SCHEMA.config.generation.modes=[GenerationMode.POSITIVE]
@SCHEMA.auth()
class FixtureIdentity:
 def get(self,case,context):return 'owner'
 def set(self,case,data,context):case.headers={**(case.headers or {}),'Authorization':'Bearer '+data}
@pytest.fixture(scope='session')
def api(tmp_path_factory):
 assert os.environ.get('EIGHTI_TEST_DATABASE_URL'),'explicit disposable DB required'
 folder=tmp_path_factory.mktemp('eighti-api');ready=folder/'ready';stop=folder/'stop';overlay=folder/'overlay.json'
 overlay.write_text(json.dumps({'Replace':{str(ROOT/'contract_fixture_test.go'):str(ROOT/'qa/fixture_test.go.txt')}}))
 with (folder/'fixture.log').open('w') as log:
  p=subprocess.Popen(['go','test','-race','-count=1','-overlay',str(overlay),'-run','^TestRESTContractFixture$','.'],cwd=ROOT,env={**os.environ,'EIGHTI_FIXTURE_READY':str(ready),'EIGHTI_FIXTURE_STOP':str(stop)},stdout=log,stderr=subprocess.STDOUT)
  try:
   for _ in range(300):
    assert p.poll() is None,(folder/'fixture.log').read_text()
    if ready.exists():break
    time.sleep(.1)
   else:raise AssertionError('real Go API did not start')
   yield json.loads(ready.read_text())['baseURL']
  finally:
   stop.touch()
   try:p.wait(timeout=10)
   except subprocess.TimeoutExpired:p.kill();p.wait(timeout=5)
   assert p.returncode==0,(folder/'fixture.log').read_text()
@SCHEMA.parametrize()
@settings(max_examples=8,phases=(Phase.generate,),deadline=None)
def test_generated_real_api(case,api):
 response=case.call(base_url=api)
 case.validate_response(response)
 assert response.status_code!=500,response.text
@pytest.mark.parametrize('method,path',[(m.upper(),p) for p,ops in DOC['paths'].items() for m in ops])
def test_every_route_rejects_anonymous(method,path,api):
 path=path.replace('{sessionRef}','agent_'+'0'*32).replace('{operationId}','op_'+'0'*32)
 response=requests.request(method,api+path,json={},timeout=5)
 assert response.status_code==401
 assert response.json()['operationId'].startswith('op_')
def test_workflow_permissions_sessions_and_durable_operation(api):
 def call(method,path,user='owner',body=None):return requests.request(method,api+path,json=body,headers={'Authorization':'Bearer '+user},timeout=5)
 draft={'name':'rest-lifecycle','description':'review this workflow','workflow':'inspect only','visibility':'personal'}
 assert call('POST','/v1/skills','viewer',draft).status_code==403
 created=call('POST','/v1/skills',body=draft);assert created.status_code==200,created.text
 ref=created.json()['result']['skillRef'];op=created.json()['operationId']
 assert call('POST','/v1/skills/load',body={'skillRef':ref,'instruction':'inspect'}).status_code==404
 assert call('POST','/v1/workflows/review','foreign',{'skillRef':ref,'publish':True}).status_code==403
 reviewed=call('POST','/v1/workflows/review','reviewer',{'skillRef':ref,'publish':True});assert reviewed.status_code==200,reviewed.text
 assert call('POST','/v1/skills/load',body={'skillRef':ref,'instruction':'inspect'}).status_code==200
 assert call('POST','/v1/skills/load','foreign',{'skillRef':ref,'instruction':'inspect'}).status_code==404
 record=call('GET','/v1/operations/'+op);assert record.status_code==200 and record.json()['result']['state']=='Completed'
 assert call('GET','/v1/operations/'+op,'foreign').status_code==404
 created=call('POST','/v1/sessions',body={'displayName':'Independent Agent','activityCategory':'review'});assert created.status_code==200
 session=created.json()['result']['agentRef']
 assert call('GET','/v1/agents').status_code==200
 assert call('POST','/v1/sessions/'+session+'/describe','foreign',{'displayName':'Stolen','activityCategory':'review'}).status_code==404
 assert call('DELETE','/v1/sessions/'+session).status_code==200
 assert call('POST','/v1/sessions/'+session+'/describe',body={'displayName':'Expired','activityCategory':'review'}).status_code==404
