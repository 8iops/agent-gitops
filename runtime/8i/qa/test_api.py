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

@pytest.mark.parametrize('path,field,base',[
 ('/v1/skills','description',{'name':'blank-repro','description':'valid','workflow':'valid'}),
 ('/v1/skills','workflow',{'name':'blank-repro','description':'valid','workflow':'valid'}),
 ('/v1/sessions','displayName',{'displayName':'valid','activityCategory':'planning'}),
 ('/v1/presence/upsert','displayName',{'sessionRef':'blank-presence-fixture','displayName':'valid','activityCategory':'testing','reportedState':'working'}),
])
@pytest.mark.parametrize('blank',['\n','\u0085','\u00a0','\u2003','\u3000',' \t\r\n'])
def test_blank_contract_reproduction(api,path,field,base,blank):
 import jsonschema
 body={**base,field:blank}
 schema=DOC['paths'][path]['post']['requestBody']['content']['application/json']['schema']
 with pytest.raises(jsonschema.ValidationError):jsonschema.validate(body,schema)
 response=requests.post(api+path,json=body,headers={'Authorization':'Bearer owner'})
 assert response.status_code==400,response.text
 jsonschema.validate(response.json(),DOC['components']['schemas']['Error'])

@pytest.mark.parametrize('path,body',[
 ('/v1/skills',{'name':'unicode-repro','description':'界'*500,'workflow':'界'*12000}),
 ('/v1/sessions',{'displayName':'界'*120,'activityCategory':'planning'}),
 ('/v1/presence/upsert',{'sessionRef':'unicode-presence-fixture','displayName':'界'*80,'activityCategory':'testing','reportedState':'working'}),
 ('/v1/presence/upsert',{'sessionRef':'control-presence-fixture','displayName':'\x1c','activityCategory':'testing','reportedState':'working'}),
])
def test_unicode_character_limits(api,path,body):
 case=SCHEMA[path]['POST'].Case(body=body,headers={'Authorization':'Bearer owner'})
 response=case.call(base_url=api)
 case.validate_response(response)
 assert response.status_code==200,response.text


def test_malformed_connection_ref_does_not_reach_postgres(api):
 case=SCHEMA['/v1/connections/revoke']['POST'].Case(body={'connectionRef':'\x10\x00invalid'},headers={'Authorization':'Bearer owner'})
 response=case.call(base_url=api)
 case.validate_response(response)
 assert response.status_code==404,response.text


@pytest.mark.parametrize('query,valid',[
 ('\u00a0\U0010ba0d',False),('a',False),(' a ',False),('\u0085界\u3000',False),
 ('ab',True),(' ab ',True),('\u00a0界文\u3000',True),('a b',True),
 ('界'*500,True),('\u00a0'+'界'*500+'\u3000',True),('界'*501,False),
 ('\u00a0'+'界'*501+'\u3000',False),('\n',False),
])
def test_trimmed_search_contract_boundaries(api,query,valid):
 import jsonschema
 schema=DOC['paths']['/v1/skills']['get']['parameters'][0]['schema']
 if valid:jsonschema.validate(query,schema)
 else:
  with pytest.raises(jsonschema.ValidationError):jsonschema.validate(query,schema)
 response=requests.get(api+'/v1/skills',params={'query':query},headers={'Authorization':'Bearer owner'})
 assert response.status_code==(200 if valid else 400),response.text
 if valid:
  case=SCHEMA['/v1/skills']['GET'].Case(query={'query':query},headers={'Authorization':'Bearer owner'})
  case.validate_response(response)
 else:jsonschema.validate(response.json(),DOC['components']['schemas']['Error'])


def test_external_presence_native_lifecycle(api):
 def call(path,user='owner',body=None):return requests.post(api+path,json=body,headers={'Authorization':'Bearer '+user},timeout=5)
 body={'sessionRef':'qa-external-session','displayName':'External Agent','activityCategory':'testing','reportedState':'waiting'}
 first=call('/v1/presence/upsert',body=body);assert first.status_code==200,first.text
 SCHEMA['/v1/presence/upsert']['POST'].Case(body=body,headers={'Authorization':'Bearer owner'}).validate_response(first)
 second=call('/v1/presence/upsert',body=body);assert second.status_code==200
 a,b=first.json()['result'],second.json()['result'];assert a['agentRef']==b['agentRef'] and a['statusStartedAt']==b['statusStartedAt']
 assert call('/v1/presence/end','foreign',{'sessionRef':body['sessionRef']}).json()['result']['ended'] is False
 assert call('/v1/presence/end',body={'sessionRef':body['sessionRef']}).json()['result']['ended'] is True
 assert call('/v1/presence/end',body={'sessionRef':body['sessionRef']}).json()['result']['ended'] is False
 assert call('/v1/presence/upsert',body={**body,'reportedState':'invented'}).status_code==400
 assert call('/v1/presence/upsert',body={**body,'organizationRef':'foreign'}).status_code==400


@pytest.mark.parametrize('path,body',[
 ('/v1/skills',{'name':'nul-repro','description':'has\x00nul','workflow':'valid'}),
 ('/v1/skills',{'name':'nul-repro','description':'valid','workflow':'has\x00nul'}),
 ('/v1/sessions',{'displayName':'has\x00nul','activityCategory':'planning'}),
 ('/v1/presence/upsert',{'sessionRef':'nul-presence-fixture','displayName':'has\x00nul','activityCategory':'testing','reportedState':'working'}),
])
def test_nul_text_is_explicit_client_error(api,path,body):
 import jsonschema
 with pytest.raises(jsonschema.ValidationError):jsonschema.validate(body,DOC['paths'][path]['post']['requestBody']['content']['application/json']['schema'])
 response=requests.post(api+path,json=body,headers={'Authorization':'Bearer owner'},timeout=5)
 assert response.status_code==400,response.text


def test_reviewed_model_task(api, tmp_path):
    from local_model import complete

    model = json.loads((ROOT / "qa/scenarios.json").read_text())["model"]

    def call(method, path, body=None, user="model-user", expected=200):
        response = requests.request(method, api + "/v1/" + path, json=body,
                                    headers={"Authorization": "Bearer " + user},
                                    allow_redirects=False, timeout=5)
        assert response.status_code == expected
        return response.json().get("result")

    created = call("POST", "skills", {"name": "model-canary", "description": "Synthetic completion",
                                      "workflow": "Complete the sentence with a city.", "visibility": "personal"})
    ref = created["skillRef"]
    call("POST", "workflows/review", {"skillRef": ref, "publish": True}, user="reviewer")
    loaded = call("POST", "skills/load", {"skillRef": ref, "instruction": model["prompt"]})
    assert loaded["task"] == model["prompt"]
    answer = complete(model, loaded["task"], tmp_path)
    assert answer == model["answer"]
    session = call("POST", "sessions", {"displayName": "Canary", "activityCategory": "testing"})["agentRef"]
    route = "sessions/" + session
    try:
        call("POST", route + "/describe", {"displayName": answer, "activityCategory": "testing"})
        own = [a for a in call("GET", "agents")["agents"] if a["agentRef"] == session]
        assert [a["displayName"] for a in own] == [answer]
        assert all(a["agentRef"] != session for a in call("GET", "agents", user="foreign")["agents"])
    finally:
        call("DELETE", route)
    assert all(a["agentRef"] != session for a in call("GET", "agents")["agents"])
