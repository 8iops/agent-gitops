"""Opt-in actual local provider acceptance. Input is private disposable-stack state.
Never run with a production origin/token. No arbitrary generated mail recipients.
"""
import json, os, stat, time
from pathlib import Path
import schemathesis
p=Path(os.environ['EIGHTI_REAL_PROVIDER_STATE'])
assert stat.S_IMODE(p.stat().st_mode)==0o600
s=json.loads(p.read_text());assert s['https'].startswith('https://localhost:')
assert s['runtimeURL'].startswith('http://127.0.0.1:')
root=Path(__file__).resolve().parents[2]
schema=schemathesis.openapi.from_path(root/'stalwart-openapi.json')
checks=schemathesis.checks.CHECKS.get_all(); count=0; covered=set()
def call(path,body,who='alice',expected=200):
 global count
 headers={'Authorization':'Bearer '+s['tokens'][who]}
 case=schema[path]['POST'].Case(body={'connectionRef':s['connections'][who],**body})
 response=case.call(base_url=s['runtimeURL'],headers=headers)
 case.validate_response(response,checks=checks,headers=headers,transport_kwargs={'base_url':s['runtimeURL']})
 assert response.status_code==expected,(path,response.status_code,response.text[:1000])
 count+=1;covered.add(path);return response.json()
for path,body in {
 '/v1/mail/query':{'text':s['mailMarker']},
 '/v1/mail/read':{'id':s['recipientMail']['items'][0]['id']},
 '/v1/mail/mailboxes':{},
 '/v1/calendar/query':{'after':'2026-12-08T00:00:00Z','before':'2026-12-09T00:00:00Z','timeZone':'UTC'},
 '/v1/calendar/read':{'id':s['eventId'],'timeZone':'UTC'},'/v1/calendar/calendars':{},
 '/v1/contacts/query':{'text':'8i'},'/v1/contacts/read':{'id':s['contactId']},'/v1/contacts/addressbooks':{},
 '/v1/files/list':{},'/v1/files/read':{'href':s['fileHref']},
 '/v1/admin/accounts/query':{'domainId':'b','position':0,'limit':10},
 '/v1/admin/read':{'object':'Account','id':s['alice']['accountId']},
}.items():call(path,body,'admin' if '/admin/' in path else 'bob' if path=='/v1/mail/read' else 'alice')
for name,who,body in [
 ('mail/send','alice',{'mail':{'from':s['alice']['username'],'to':[{'email':s['bob']['username']}],'subject':'8i isolated schema acceptance','text':'Local canary only'}}),
 ('calendar/respond','alice',{'id':s['eventId'],'response':'accepted'}),
 ('admin/update','admin',{'object':'Account','id':s['alice']['accountId'],'patch':{'description':'8i actual provider schema verified'}}),
 ('admin/provision','admin',{'domainId':'b','name':'qa-'+str(time.time_ns()),'description':'credential-free local canary'}),
]:
 plan=call('/v1/'+name+'/plan',body,who)
 apply={'planHash':plan['planHash'],'idempotencyKey':'real-schema-'+str(time.time_ns())}
 call('/v1/'+name+'/apply',apply,who)
 call('/v1/'+name+'/apply',apply,who,409)
for path in schema.raw_schema['paths']:
 call(path,{'unexpected': True},'alice',400) if '/admin/' not in path else call(path,{'unexpected': True},'admin',400)
assert covered==set(schema.raw_schema['paths'])
print(json.dumps({'actualProvider':True,'version':'Stalwart 1.0.1','operations':len(covered),'calls':count,'checks':schemathesis.checks.CHECKS.get_all_names(),'generatedCases':0,'scope':'isolated local canary; real OIDC/PG/JMAP/DAV; no production; no credential rotation HTTP'}))
