#!/usr/bin/env python3
"""Black-box disposable customer acceptance: real OIDC bearer custody, never authFunc."""
import argparse,json,os,stat,sys,time,secrets
from pathlib import Path
import requests,schemathesis
from importlib.metadata import version
from all_checks_support import instrument,coverage_meta,CoverageScenario
from hypothesis import given,settings,Phase,HealthCheck
from hypothesis.reporting import with_reporter
from schemathesis.generation.modes import GenerationMode

ROOT=Path(__file__).resolve().parents[1]
def main():
 p=argparse.ArgumentParser();p.add_argument('--base-url',required=True);p.add_argument('--ca-file',required=True);p.add_argument('--token-directory',required=True);p.add_argument('--report',required=True);p.add_argument('--provider-endpoint',required=True);p.add_argument('--binding-ref',required=True);p.add_argument('--credential-ref');p.add_argument('--core-only',action='store_true');p.add_argument('--confirm-disposable',action='store_true');p.add_argument('--generated-examples',type=int,default=2);a=p.parse_args()
 if not a.confirm_disposable or not a.base_url.startswith('https://') or not a.provider_endpoint.startswith('https://') or not 1<=a.generated_examples<=10:raise SystemExit('explicit disposable HTTPS acceptance configuration required')
 if not a.credential_ref and not a.core_only:raise SystemExit('complete connection lifecycle requires a real configured credential reference; use explicit --core-only to record that gap')
 def token(user):
  fd=os.open(Path(a.token_directory)/(user+'-bearer'),os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
  try:
   s=os.fstat(fd)
   if not stat.S_ISREG(s.st_mode) or s.st_uid!=os.getuid() or s.st_mode&0o077 or s.st_size>16384:raise RuntimeError('unsafe token custody')
   raw=os.read(fd,16385).decode().strip()
  finally:os.close(fd)
  if not raw or any(x in raw for x in ('\r','\n','\x00')):raise RuntimeError('invalid token custody')
  return raw
 for user in ('owner','reviewer','viewer','foreign'):token(user)
 doc=json.loads((ROOT/'openapi.json').read_text());schema=schemathesis.openapi.from_dict(doc)
 ops={op['operationId']:(path,method) for path,methods in doc['paths'].items() for method,op in methods.items()}
 report={'scope':'independent-disposable-customer','realOIDC':True,'fakeAuthenticator':False,'checks':[],'canonicalOperations':len(ops),'unverified':[],'capabilityGaps':['published workflow withdrawal is not exposed by draft-review API; Catalog revoke is tested separately'],'complete':False,'phaseStatus':{'contractDiscovery':'pending','httpCoverage':'pending','deterministicBusiness':'pending','generated':'pending'}}
 registered=schemathesis.checks.CHECKS.get_all();report['frameworkVersion']=version('schemathesis');report['registeredChecks']=[c.__name__ for c in registered];report['configuredChecks']=[c.__name__ for c in registered];report['excludedChecks']=[];all_checks=instrument(registered,report)
 @schema.auth(refresh_interval=None,retry_on=[])
 class RealCustody:
  def get(self,case,context):return token('owner')
  def set(self,case,data,context):case.headers={**(case.headers or {}),'Authorization':'Bearer '+data}
 session=requests.Session();session.trust_env=False
 report['httpResponses']=[]
 def record_http(response,*args,**kwargs):
  trace=None
  try:trace=response.json().get('operationId')
  except (ValueError,AttributeError):pass
  report['httpResponses'].append({'method':response.request.method,'status':response.status_code,'operationId':trace,'operationHeader':response.headers.get('X-Operation-ID')})
 session.hooks['response'].append(record_http)
 def validate(case,response):
  case.validate_response(response,checks=all_checks,headers=case.headers,transport_kwargs={'base_url':a.base_url,'session':session,'verify':a.ca_file,'timeout':15})
 counts={'positive':0,'negative':0}
 def call(op,user='owner',body=None,path=None,query=None,expected=200):
  route,method=ops[op]
  if path:
   for key,value in path.items():route=route.replace('{'+key+'}',value)
  body_args={'body':body} if body is not None else {}
  case=schema[ops[op][0]][method.upper()].Case(query=query,path_parameters=path or {},headers={'Authorization':'Bearer '+token(user)},**body_args)
  response=session.request(method,a.base_url.rstrip('/')+route,json=body,params=query,headers=case.headers,verify=a.ca_file,timeout=15,allow_redirects=False)
  if response.status_code!=expected:raise RuntimeError(op+': unexpected HTTP '+str(response.status_code))
  try:validate(case,response)
  except Exception:raise RuntimeError(op+': contract validation failed') from None
  payload=response.json()
  if payload.get('operationId')!=response.headers.get('X-Operation-ID'):raise RuntimeError(op+': operation header/body correlation mismatch')
  report['checks'].append({'operation':op,'actor':user,'status':response.status_code,'operationId':payload.get('operationId')})
  return payload
 try:
  report['phaseStatus']['contractDiscovery']='running'
  published=session.get(a.base_url.rstrip('/')+'/api/openapi.json',verify=a.ca_file,timeout=15,allow_redirects=False)
  if published.status_code!=200 or published.json()!=doc:raise RuntimeError('deployed contract differs from this runner')
  report['phaseStatus']['contractDiscovery']='passed';report['phaseStatus']['httpCoverage']='running'
  # Actual missing-auth, unsupported-method and OPTIONS probes retain honest coverage metadata.
  report['httpCoverageProbes']=[]
  for name,(route,method) in ops.items():
   params={key:('agent_'+'0'*32 if key=='sessionRef' else 'op_'+'0'*32) for key in ('sessionRef','operationId') if '{'+key+'}' in route}
   for probe_method,expected,meta,headers in [(method.upper(),401,coverage_meta(CoverageScenario.MISSING_PARAMETER,True),{}),('TRACE',405,coverage_meta(CoverageScenario.UNSPECIFIED_HTTP_METHOD),{'Authorization':'Bearer '+token('owner')}),('OPTIONS',405,coverage_meta(CoverageScenario.UNSPECIFIED_HTTP_METHOD),{'Authorization':'Bearer '+token('owner')})]:
    body_args={'body':{}} if probe_method==method.upper() and 'requestBody' in doc['paths'][route][method] else {}
    case=schema[route][method.upper()].Case(method=probe_method,path_parameters=params,headers=headers,_meta=meta,**body_args)
    response=case.call(base_url=a.base_url,session=session,verify=a.ca_file,timeout=15)
    if response.status_code!=expected:raise RuntimeError(name+': deterministic HTTP coverage '+probe_method+' returned '+str(response.status_code))
    validate(case,response);report['httpCoverageProbes'].append({'operation':name,'method':probe_method,'status':response.status_code})
  report['phaseStatus']['httpCoverage']='passed';report['phaseStatus']['deterministicBusiness']='running'
  org=call('listAgents')['result']['organizationRef'];foreign_org=call('listAgents','foreign')['result']['organizationRef']
  if org==foreign_org:raise RuntimeError('foreign fixture identity must use another organization')
  suffix=secrets.token_hex(6);name='oidc-'+suffix
  draft={'name':name,'description':'Independent OIDC acceptance','workflow':'Read the current fixture safely','visibility':'tenant'}
  call('submitSkill','viewer',draft,expected=403)
  submitted=call('submitSkill',body=draft);skill=submitted['result']['skillRef'];op=submitted['operationId']
  call('reviewSkill',body={'skillRef':skill,'publish':True},expected=403)
  call('reviewSkill','reviewer',{'skillRef':skill,'publish':True})
  matches=call('searchSkills',query={'query':name})['result']['matches']
  if not any(item.get('skillRef')==skill for item in matches):raise RuntimeError('published skill absent from real search')
  loaded=call('loadSkill',body={'skillRef':skill,'instruction':'Inspect this fixture'})['result']['skill']
  if loaded.get('skillRef')!=skill or loaded.get('workflow')!=draft['workflow']:raise RuntimeError('loaded workflow differs from submitted data')
  call('loadSkill','foreign',{'skillRef':skill,'instruction':'Inspect this fixture'},expected=404)
  if call('getOperation',path={'operationId':op})['result']['state']!='Completed':raise RuntimeError('operation receipt not durably completed')
  call('getOperation','foreign',path={'operationId':op},expected=404);call('getOperation','viewer',path={'operationId':op},expected=404)
  rejected=call('submitSkill',body={**draft,'name':name+'-reject'})['result']['skillRef']
  call('reviewSkill','reviewer',{'skillRef':rejected,'publish':False})
  call('loadSkill',body={'skillRef':rejected,'instruction':'Inspect rejected draft'},expected=404)
  desc={'displayName':'Independent session','activityCategory':'testing'}
  ref=call('createSession',body=desc)['result']['agentRef'];desc['displayName']='Updated independent session';call('describeSession',body=desc,path={'sessionRef':ref})
  if not any(item.get('agentRef')==ref and item.get('displayName')==desc['displayName'] for item in call('listAgents')['result']['agents']):raise RuntimeError('session description readback mismatch')
  call('describeSession','foreign',desc,path={'sessionRef':ref},expected=404);call('describeSession','viewer',desc,path={'sessionRef':ref},expected=404);call('endSession',path={'sessionRef':ref});call('describeSession',body=desc,path={'sessionRef':ref},expected=404)
  if any(item.get('agentRef')==ref for item in call('listAgents')['result']['agents']):raise RuntimeError('ended session remains visible')
  presence={'sessionRef':'oidc-session-'+suffix,'displayName':'Independent Agent','activityCategory':'testing','reportedState':'waiting'}
  first=call('upsertPresence',body=presence)['result'];second=call('upsertPresence',body=presence)['result']
  if first['agentRef']!=second['agentRef'] or first['statusStartedAt']!=second['statusStartedAt']:raise RuntimeError('presence identity or heartbeat state changed')
  if call('endPresence','foreign',{'sessionRef':presence['sessionRef']})['result']['ended']:raise RuntimeError('foreign presence end accepted')
  if not any(item.get('agentRef')==first['agentRef'] for item in call('listAgents')['result']['agents']):raise RuntimeError('foreign end modified owner presence')
  call('endPresence',body={'sessionRef':presence['sessionRef']})
  definition={'class':'integration.mcp.self','endpoint':a.provider_endpoint,'protocol':'streamable-http','bindingRef':a.binding_ref,'authMode':'binding-reference'}
  publication={'serverRef':name,'definition':definition,'tools':[{'name':'workflow-search','upstreamName':'dynamic_skill_search','inputSchema':{'type':'object','properties':{'query':{'type':'string'}},'required':['query'],'additionalProperties':False}}]}
  call('publishCatalogRevision','viewer',publication,expected=403)
  rev=call('publishCatalogRevision',body=publication)['result'];change={'serverRef':name,'revisionRef':rev['revisionRef'],'expectedSequence':rev['sequence']}
  change['expectedSequence']=call('setCatalogAudiences',body={**change,'audiences':[org]})['result']['sequence']
  change['expectedSequence']=call('activateCatalogRevision',body=change)['result']['sequence']
  call('listCatalogPublications');call('listCatalog')
  invocation={'serverRef':name,'revisionRef':rev['revisionRef'],'toolName':'workflow-search','arguments':{'query':'fixture'}}
  def invoke_result(user):
   result=call('invokeCatalog',user,invocation)['result']['upstreamResult']
   if result.get('isError'):raise RuntimeError('provider returned a tool error')
   value=result.get('structuredContent')
   if not isinstance(value,dict):
    value={}
    for content in result.get('content',[]):
     if content.get('type')=='text':
      try:value=json.loads(content.get('text',''))
      except ValueError:continue
      if isinstance(value,dict):break
   if not isinstance(value,dict) or value.get('tenantRef')!=org or not isinstance(value.get('matches'),list):raise RuntimeError('actual provider business output mismatch')
  invoke_result('owner');call('invokeCatalog','viewer',invocation,expected=403);call('invokeCatalog','foreign',invocation,expected=404)
  change['expectedSequence']=call('setCatalogAudiences',body={**change,'audiences':[org,foreign_org]})['result']['sequence'];invoke_result('foreign')
  change['expectedSequence']=call('setCatalogAudiences',body={**change,'audiences':[org]})['result']['sequence'];call('invokeCatalog','foreign',invocation,expected=404)
  call('activateCatalogRevision',body={**change,'expectedSequence':0},expected=409)
  change['expectedSequence']=call('revokeCatalogRevision',body=change)['result']['sequence'];call('invokeCatalog',body=invocation,expected=404);call('activateCatalogRevision',body=change,expected=409)
  if any(item.get('serverRef')==name for item in call('listCatalog')['result']['items']):raise RuntimeError('revoked publication remains discoverable')
  call('listConnections')
  if a.credential_ref:
   connection=call('registerConnection',body={'credentialRef':a.credential_ref,'scopes':['mail.read']})['result']['connectionRef'];call('revokeConnection',body={'connectionRef':connection})
  else:report['unverified'].append('registerConnection/revokeConnection business lifecycle requires configured Stalwart credential custody')
  # Generated data is sent to the actual deployed binary; only authentication
  # is supplied from real custody, without modifying generated bodies/queries.
  report['phaseStatus']['deterministicBusiness']='passed';report['phaseStatus']['generated']='running'
  report['negativeNotApplicable']=[];report['generatedCoverage']={}
  for name,(route,method) in ops.items():
   if a.core_only and name in ('registerConnection','revokeConnection'):continue
   operation=schema[route][method.upper()]
   for mode in (GenerationMode.POSITIVE,GenerationMode.NEGATIVE):
    report['generatedCoverage'].setdefault(name,{})[mode.value]={'status':'running','cases':0}
    @settings(max_examples=a.generated_examples,deadline=None,phases=(Phase.generate,),suppress_health_check=[HealthCheck.too_slow])
    @given(case=operation.as_strategy(generation_mode=mode,auth_storage=schema.auth))
    def check(case):
     response=case.call(base_url=a.base_url,session=session,verify=a.ca_file,timeout=15)
     if (response.status_code==401 and (mode==GenerationMode.POSITIVE or case._has_explicit_auth)) or response.status_code>=500:raise RuntimeError(name+': live authentication/dependency unavailable (HTTP '+str(response.status_code)+')')
     try:validate(case,response)
     except Exception:raise RuntimeError(name+': generated contract check failed (HTTP '+str(response.status_code)+')') from None
     report.setdefault('generatedCases',[]).append({'operation':name,'mode':mode.value,'status':response.status_code,'explicitRealAuth':case._has_explicit_auth,'negativeComponents':[key.name for key,component in (case.meta.components.items() if case.meta else []) if component.mode==GenerationMode.NEGATIVE]})
     counts['positive' if mode==GenerationMode.POSITIVE else 'negative']+=1
     report['generatedCoverage'][name][mode.value]['cases']+=1
    with with_reporter(lambda _:None):check()
    report['generatedCoverage'][name][mode.value]['status']='passed'
  report['phaseStatus']['generated']='passed'
  report['generatedPositive']=counts['positive'];report['generatedNegative']=counts['negative'];report['complete']=not report['unverified']
 except Exception as error:
  # Do not serialize schema exceptions, request headers, JWTs or response bodies.
  report['failure']=str(error) if type(error) is RuntimeError else type(error).__name__
 finally:
  report['generatedPositive']=counts['positive'];report['generatedNegative']=counts['negative']
  report['actuallyApplicableChecks']=[k for k,v in report['checkApplicability'].items() if v['applicable']>0];report['notApplicableChecks']={k:v['notApplicable'] for k,v in report['checkApplicability'].items() if v['invocations']>0 and v['applicable']==0};report['notExecutedChecks']=[k for k,v in report['checkApplicability'].items() if v['invocations']==0]
  if 'failure' in report:
   for key,value in report['phaseStatus'].items():
    if value=='running':report['phaseStatus'][key]='failed'
  target=Path(a.report);target.parent.mkdir(parents=True,exist_ok=True);fd=os.open(target,os.O_WRONLY|os.O_CREAT|os.O_TRUNC|os.O_NOFOLLOW,0o600);os.fchmod(fd,0o600)
  with os.fdopen(fd,'w') as out:json.dump(report,out,indent=2);out.write('\n')
 print(json.dumps({'complete':report['complete'],'checks':len(report['checks']),'generatedPositive':report.get('generatedPositive',0),'generatedNegative':report.get('generatedNegative',0),'unverified':report['unverified'],'failed':'failure' in report}))
 return 1 if 'failure' in report or (not report['complete'] and not a.core_only) else 0
if __name__=='__main__':sys.exit(main())
