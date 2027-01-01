"""Canonical contract for actual product routes; no host API routes are projected."""
import json
from pathlib import Path
ROOT=Path(__file__).parent
text={"type":"string"}
def obj(properties,required=()):return {"type":"object","properties":properties,"required":list(required),"additionalProperties":False}
def ref(name):return {"$ref":"#/components/schemas/"+name}
ID={"type":"string","pattern":"^op_[a-f0-9]{32}$"}
skill=obj({"skillRef":text,"tenantRef":text,"name":text,"version":{"type":"integer"},"description":text,"workflow":text,"status":{"enum":["Pending","Published","Revoked"]},"visibility":{"enum":["personal","tenant"]}},("skillRef","tenantRef","name","version","description"))
error=obj({"operationId":ID,"error":obj({"code":text,"message":text},("code","message"))},("operationId","error"))
resultTypes={"Skill":skill,"Search":obj({"tenantRef":text,"matches":{"type":"array","items":ref("Skill")}},("tenantRef","matches")),"Load":obj({"skill":ref("Skill"),"task":text,"execution":{"const":"current-agent"},"notice":text},("skill","task","execution","notice")),"Review":obj({"skillRef":text,"status":{"enum":["Published","Revoked"]}},("skillRef","status")),"Presence":obj({"agentRef":text,"published":{"const":True}},("agentRef","published")),"Ended":obj({"sessionRef":text,"ended":{"const":True}},("sessionRef","ended")),"Agents":obj({"organizationRef":text,"agents":{"type":"array","items":obj({"agentRef":text,"displayName":text,"avatarUrl":text,"activityCategory":text,"heartbeatAt":{"type":"string","format":"date-time"},"state":{"enum":["idle","working","waiting","degraded","offline"]},"statusStartedAt":{"type":"string","format":"date-time"},"expiresAt":{"type":"string","format":"date-time"}},("agentRef","displayName","activityCategory","heartbeatAt"))}},("organizationRef","agents")),"Catalog":obj({"organizationRef":text,"items":{"type":"array","items":obj({"serverRef":text,"ownerOrganization":text,"revision":text,"sequence":{"type":"integer"},"toolName":text,"inputSchema":{"type":"object"},"definition":{"type":"object"}},("serverRef","ownerOrganization","revision","sequence","toolName","inputSchema","definition"))}},("organizationRef","items")),"Invocation":obj({"serverRef":text,"revisionRef":text,"toolName":text,"upstreamResult":{"type":"object"}},("serverRef","revisionRef","toolName","upstreamResult")),"Operation":obj({"operationId":ID,"state":{"enum":["Pending","Completed","Rejected","Unknown"]},"httpStatus":{"type":["integer","null"]},"response":{"type":["object","null"]}},("operationId","state","httpStatus","response"))}
paths={}
def operation(path,method,name,output,body=None,parameters=None):
 responses={"200":{"description":"Completed product operation","content":{"application/json":{"schema":obj({"operationId":ID,"result":ref(output)},("operationId","result"))}}}}
 for code in (400,401,403,404,409,500,502,503):responses[str(code)]={"description":"Rejected or unavailable; inspect error code","content":{"application/json":{"schema":ref("Error")}}}
 op={"operationId":name,"responses":responses}
 if body:op["requestBody"]={"required":True,"content":{"application/json":{"schema":body}}}
 if parameters:op["parameters"]=parameters
 paths.setdefault(path,{})[method]=op
# Go strings.TrimSpace uses Unicode White_Space (including U+0085).
NONSPACE=r"[^\u0009-\u000d\u0020\u0085\u00a0\u1680\u2000-\u200a\u2028\u2029\u202f\u205f\u3000]"
WHITESPACE=r"[\u0009-\u000d\u0020\u0085\u00a0\u1680\u2000-\u200a\u2028\u2029\u202f\u205f\u3000]"
# Search bounds the normalized trimmed value; interior whitespace counts.
SEARCH={"type":"string","minLength":2,"pattern":"^"+WHITESPACE+"*"+NONSPACE+r"[\s\S]{0,498}"+NONSPACE+WHITESPACE+"*$"}
def meaningful(maximum):return {"type":"string","minLength":1,"maxLength":maximum,"pattern":NONSPACE,"allOf":[{"pattern":"^[^\\u0000]*$"}]}
nonempty={"type":"string","minLength":1}
operation('/v1/skills','get','searchSkills','Search',parameters=[{"name":"query","in":"query","required":True,"schema":SEARCH}])
operation('/v1/skills','post','submitSkill','Skill',obj({"name":{"type":"string","pattern":"^[a-z][a-z0-9-]{1,63}$"},"description":meaningful(500),"workflow":meaningful(32768),"visibility":{"enum":["tenant","personal"]}},('name','description','workflow')))
operation('/v1/skills/load','post','loadSkill','Load',obj({"skillRef":nonempty,"instruction":meaningful(8192)},('skillRef','instruction')))
operation('/v1/workflows/review','post','reviewSkill','Review',obj({"skillRef":nonempty,"publish":{"type":"boolean"}},('skillRef','publish')))
operation('/v1/agents','get','listAgents','Agents')
states={"enum":["idle","working","waiting","degraded","offline"]}
resultTypes['ExternalPresence']=obj({"published":{"const":True},"agentRef":text,"expiresAt":{"type":"string","format":"date-time"},"heartbeatAt":{"type":"string","format":"date-time"},"statusStartedAt":{"type":"string","format":"date-time"},"state":states},('published','agentRef','expiresAt','heartbeatAt','statusStartedAt','state'))
resultTypes['ExternalEnded']=obj({"agentRef":text,"ended":{"type":"boolean"}},('agentRef','ended'))
externalRef={"type":"string","minLength":8,"maxLength":256,"pattern":"^[^\\u0000\\r\\n]*$"}
operation('/v1/presence/upsert','post','upsertPresence','ExternalPresence',obj({"sessionRef":externalRef,"displayName":meaningful(80),"activityCategory":{"enum":["none","coordination","research","planning","implementation","review","testing","security","release","operations","reporting","waiting_approval"]},"reportedState":states},('sessionRef','displayName','activityCategory','reportedState')))
operation('/v1/presence/end','post','endPresence','ExternalEnded',obj({"sessionRef":externalRef},('sessionRef',)))
DT={"type":"string","format":"date-time"}
WORKREF={"type":"string","pattern":"^(github:(pr|run):|agenttown:(run|task):|workorder:)[!-~]{1,240}$"}
EVENT=obj({"eventId":{"type":"string","pattern":"^aae_[a-f0-9]{32}$"},"harness":{"type":"string","pattern":"^[a-z0-9][a-z0-9._-]{0,63}$"},"kind":{"enum":["tool_call","task_start","task_end","handoff","review","error"]},"toolName":{"type":["string","null"],"pattern":"^[A-Za-z0-9_.:-]{1,128}$"},"activityCategory":{"enum":["none","coordination","research","planning","implementation","review","testing","security","release","operations","reporting","waiting_approval"]},"outcome":{"enum":["ok","error","denied","timeout","cancelled"]},"errorClass":{"type":["string","null"],"pattern":"^[a-z0-9][a-z0-9_.-]{0,63}$"},"latencyMs":{"type":["integer","null"],"minimum":0,"maximum":86400000},"attemptSeq":{"type":["integer","null"],"minimum":1,"maximum":1000000},"workRef":{"oneOf":[WORKREF,{"type":"null"}]},"occurredAt":DT},("eventId","harness","kind","activityCategory","outcome","occurredAt"))
resultTypes['ActivityRecorded']=obj({"agentRef":text,"accepted":{"type":"integer"},"duplicates":{"type":"integer"}},("agentRef","accepted","duplicates"))
STORED=obj({**EVENT["properties"],"agentRef":text,"registeredAgentRef":text},("eventId","agentRef","harness","kind","activityCategory","outcome","occurredAt"))
resultTypes['Activity']=obj({"organizationRef":text,"events":{"type":"array","items":STORED}},("organizationRef","events"))
operation('/v1/activity/record','post','recordActivity','ActivityRecorded',obj({"sessionRef":externalRef,"events":{"type":"array","minItems":1,"maxItems":100,"items":EVENT}},("sessionRef","events")))
operation('/v1/activity','get','listActivity','Activity',parameters=[{"name":"since","in":"query","required":False,"schema":DT},{"name":"limit","in":"query","required":False,"schema":{"type":"integer","minimum":1,"maximum":1000}},{"name":"workRef","in":"query","required":False,"schema":WORKREF}])

describe=obj({"displayName":meaningful(120),"activityCategory":{"enum":["coordination","research","planning","implementation","review","testing","security","release","operations","reporting","waiting_approval"]}},('displayName','activityCategory'))
operation('/v1/sessions','post','createSession','Presence',describe)
param=[{"name":"sessionRef","in":"path","required":True,"schema":{"type":"string","pattern":"^agent_[a-f0-9]{32}$"}}]
operation('/v1/sessions/{sessionRef}/describe','post','describeSession','Presence',describe,param)
operation('/v1/sessions/{sessionRef}','delete','endSession','Ended',parameters=param)

CATALOG_NAME={"type":"string","pattern":"^[a-z][a-z0-9-]{1,63}$"}
REVISION={"type":"string","pattern":"^rev_[a-f0-9]{64}$"}
SEQ={"type":"integer","minimum":0,"maximum":9007199254740991}
ORG={"type":"string","pattern":"^[a-z0-9][a-z0-9_-]{0,127}$"}
resultTypes['CatalogSchema']=obj({"type":{"enum":["string","number","integer","boolean","object","array","null"]},"properties":{"type":"object","propertyNames":{"pattern":"^[^\\u0000]*$"},"additionalProperties":ref('CatalogSchema')},"items":ref('CatalogSchema'),"required":{"type":"array","uniqueItems":True,"items":{"type":"string","pattern":"^[^\\u0000]*$"}},"additionalProperties":{"type":"boolean"},"description":meaningful(2048)})
UPSTREAM=obj({"class":{"type":"string","pattern":"^integration\\.mcp\\.[a-z][a-z0-9._-]{0,95}$"},"endpoint":{"type":"string","format":"uri","pattern":"^https://[^/?#@]+(?:/[^?#]*)?$"},"protocol":{"const":"streamable-http"},"authMode":{"const":"binding-reference"},"bindingRef":{"type":"string","minLength":1,"maxLength":256,"pattern":"^[^\\u0000\\r\\n]*$"}},('class','endpoint','protocol','authMode','bindingRef'))
UPSTREAM["properties"]["class"]["not"]={"const":"integration.mcp.meta"}
LOCAL_META=obj({
 "class":{"const":"integration.mcp.meta"},
 "endpoint":{"const":"/v1/meta/operations"},
 "protocol":{"const":"local-openapi"},
 "authMode":{"const":"caller"},
 "bindingRef":UPSTREAM["properties"]["bindingRef"]
},UPSTREAM["required"])
DEFINITION={"oneOf":[UPSTREAM,LOCAL_META]}
TOOL=obj({"name":{"type":"string","pattern":"^[A-Za-z0-9_.-]{1,128}$"},"upstreamName":{"type":"string","pattern":"^[A-Za-z0-9_.-]{1,128}$"},"inputSchema":{"allOf":[ref('CatalogSchema'),{"type":"object","required":["type"],"properties":{"type":{"const":"object"}}}]}},('name','upstreamName','inputSchema'))
resultTypes['CatalogRevision']=obj({"serverRef":CATALOG_NAME,"revisionRef":REVISION,"sequence":SEQ,"revoked":{"type":"boolean"}},('serverRef','revisionRef','sequence','revoked'))
resultTypes['CatalogChange']=obj({"serverRef":CATALOG_NAME,"revisionRef":REVISION,"sequence":SEQ,"active":{"type":"boolean"}},('serverRef','revisionRef','sequence','active'))
resultTypes['CatalogPublications']=obj({"items":{"type":"array","items":obj({"serverRef":CATALOG_NAME,"revisionRef":REVISION,"sequence":SEQ,"active":{"type":"boolean"},"revoked":{"type":"boolean"},"definition":DEFINITION,"tools":{"type":"array","items":TOOL},"audiences":{"type":"array","items":ORG}},('serverRef','revisionRef','sequence','active','revoked','definition','tools','audiences'))}},('items',))
def publication(definition,tool):
 return obj({"serverRef":CATALOG_NAME,"definition":definition,"tools":{"type":"array","minItems":1,"maxItems":64,"items":tool}},('serverRef','definition','tools'))
local_tool={"oneOf":[obj({"name":{"const":name},"upstreamName":{"const":name},"inputSchema":TOOL["properties"]["inputSchema"]},TOOL["required"]) for name in ("definition.update","agent.register","access.grant","access.revoke")]}
operation('/v1/catalog/revisions','post','publishCatalogRevision','CatalogRevision',{"oneOf":[publication(UPSTREAM,TOOL),publication(LOCAL_META,local_tool)]})
change={"serverRef":CATALOG_NAME,"revisionRef":REVISION,"expectedSequence":SEQ}
operation('/v1/catalog/audiences','post','setCatalogAudiences','CatalogChange',obj({**change,"audiences":{"type":"array","maxItems":128,"uniqueItems":True,"items":ORG}},('serverRef','revisionRef','expectedSequence','audiences')))
operation('/v1/catalog/activate','post','activateCatalogRevision','CatalogChange',obj(change,tuple(change)))
operation('/v1/catalog/revoke','post','revokeCatalogRevision','CatalogChange',obj(change,tuple(change)))
operation('/v1/catalog/publications','get','listCatalogPublications','CatalogPublications')

operation('/v1/catalog','get','listCatalog','Catalog')
operation('/v1/catalog/invoke','post','invokeCatalog','Invocation',obj({"serverRef":nonempty,"revisionRef":nonempty,"toolName":nonempty,"arguments":{"type":"object"}},('serverRef','revisionRef','toolName','arguments')))
operation('/v1/operations/{operationId}','get','getOperation','Operation',parameters=[{"name":"operationId","in":"path","required":True,"schema":ID}])
nullableString={"type":["string","null"]}
usageLabel={"type":"string","pattern":"^[A-Za-z0-9 ._()+-]{0,60}$"}
usageWindow=obj({"name":usageLabel,"minutes":{"type":"integer","minimum":1,"maximum":527040},"usedPercent":{"type":"number","minimum":0,"maximum":1000},"resetsAt":{"type":"integer","minimum":1,"maximum":4102444800}},("minutes","usedPercent","resetsAt"))
activityKind={"enum":["choose","talk","solve","review","plan"]}
ACTIVITY=obj({"kinds":{"type":"array","minItems":1,"maxItems":5,"items":obj({"kind":activityKind,"turns":{"type":"integer","minimum":1,"maximum":1000000},"tokens":{"type":"integer","minimum":0,"maximum":1000000000000}},("kind","turns","tokens"))},"last":obj({"kind":activityKind,"repository":{"type":"string","pattern":"^[A-Za-z0-9_.-]{1,100}/[A-Za-z0-9_.-]{1,100}$"},"number":{"type":"integer","minimum":1,"maximum":2147483647},"at":{"type":"integer","minimum":1,"maximum":4102444800}},("kind","repository","number","at")),"talks":{"type":"array","maxItems":12,"items":{**obj({"to":{"type":"string","pattern":"^[a-z]{2,20}$"},"channel":{"enum":["direct","discussion"]},"repository":{"type":"string","pattern":"^[A-Za-z0-9_.-]{1,100}/[A-Za-z0-9_.-]{1,100}$"},"number":{"type":"integer","minimum":1,"maximum":2147483647},"title":{"type":"string","maxLength":160},"text":{"type":"string","minLength":1,"maxLength":600},"image":{"type":"string","pattern":r"^https://raw\.githubusercontent\.com/8iops/agent-gitops/page-pictures/[a-z0-9-]{1,80}/\d{4}-\d\d-\d\d-\d{4}-(desktop|phone)\.jpg$"},"data":obj({"title":{"type":"string","minLength":1,"maxLength":80},"columns":{"type":"array","minItems":1,"maxItems":3,"items":{"type":"string","minLength":1,"maxLength":20}},"rows":{"type":"array","minItems":2,"maxItems":8,"items":obj({"label":{"type":"string","minLength":1,"maxLength":60},"values":{"type":"array","minItems":1,"maxItems":3,"items":{"type":"number","minimum":0,"maximum":1000000000}}},("label","values"))},"url":{"type":"string","pattern":r"^https://github\.com/[A-Za-z0-9_.-]{1,100}/[A-Za-z0-9_.-]{1,100}/(actions|pulls|pull/[0-9]{1,10}/files)(\?[A-Za-z0-9=%+.-]{1,300})?$"}},("title","columns","rows","url")),"at":{"type":"integer","minimum":1,"maximum":4102444800}},("to","title","text","at")),"anyOf":[{"properties":{"channel":{"const":"discussion"}},"required":["repository","number"]},{"properties":{"channel":{"const":"direct"},"repository":False,"number":False},"required":["channel"]}]}}},("kinds",))
USAGE=obj({"activity":ACTIVITY,"service":{"enum":["chatgpt","claude","antigravity"]},"plan":usageLabel,"pool":{"type":"string","pattern":"^[a-f0-9]{16}$"},"windows":{"type":"array","minItems":1,"maxItems":8,"items":usageWindow},"reached":{"type":"boolean"},"readAt":{"type":"integer","minimum":1,"maximum":4102444800}},("service","pool","windows","readAt"))
hiveRoutes=obj({"routeRef":text,"agentRef":text,"label":text,"seenAt":nullableString,"expiresAt":text,"usage":{"oneOf":[USAGE,{"type":"null"}]}})
hiveMessages=obj({"protocol":{"enum":["Plugin","Mailbox","A2A",None]},"sourceAgentRef":nullableString,"routeRef":text,"messageRef":text,"body":text,"createdAt":text,"ackedAt":nullableString,"state":text,"updatedAt":nullableString,"reply":nullableString,"tools":{"type":["array","null"],"items":text}})
resultTypes["HiveContext"]=obj({"organizationRef":text,"routes":{"type":"array","items":hiveRoutes},"messages":{"type":"array","items":hiveMessages}},("organizationRef","routes","messages"))
resultTypes["HiveAccepted"]=obj({"accepted":{"type":"boolean"}},("accepted",))
operation("/v1/hive/context","get","getHiveContext","HiveContext")
def variant(states,message=False,reply=False):
 props=dict(routeRef=dict(type='string',pattern='^[a-zA-Z0-9_.:-]{1,128}$'),state=dict(type='string',enum=states),messageRef=dict(type='string',pattern='^msg_[a-zA-Z0-9_-]{1,124}$') if message else dict(const=''),reply=dict(type='string',pattern=r'^[^\x00]*\S[^\x00]*$',maxLength=8192) if reply else dict(const=''),tools=dict(type='array',maxItems=32 if message else 0,items=dict(type='string',pattern='^[a-zA-Z0-9_.:-]{1,120}$')))
 return dict(type='object',properties=props,required=['routeRef','state']+['messageRef']*message+['reply']*reply,additionalProperties=False)
operation("/v1/hive/report","post","reportHiveActivity","HiveAccepted",dict(oneOf=[variant(['idle']),variant(['working','deferred'],True),variant(['completed'],True,True)]))
operation("/v1/hive/usage","post","reportAgentUsage","HiveAccepted",obj({"routeRef":meaningful(128),"usage":USAGE},("routeRef","usage")))
operation("/v1/hive/grade","post","gradeWorkOrder","HiveAccepted",{**obj({"messageRef":meaningful(128),"passed":dict(type="integer",minimum=0,maximum=10000),"failed":dict(type="integer",minimum=0,maximum=10000)},("messageRef","passed","failed")),"anyOf":[{"properties":{"passed":{"minimum":1}}},{"properties":{"failed":{"minimum":1}}}]})
resultTypes["InboxReceipt"]=obj({"messageRef":text,"ackedAt":{"type":["string","null"],"format":"date-time"}},("messageRef","ackedAt"))
fields={"routeRef":text,"replyTo":{"type":["string","null"]},"messageRef":text,"sender":text,"threadRef":text,"body":text,"createdAt":{"type":"string","format":"date-time"}}
resultTypes["InboxMessages"]=obj({"messages":{"type":"array","maxItems":50,"items":obj(fields,fields)}},("messages",))
route={"routeRef":meaningful(128)}
operation("/v1/inbox/send","post","sendInboxMessage","InboxReceipt",obj({**route,"replyTo":meaningful(128),"requestKey":meaningful(128),"body":meaningful(8192)},("routeRef","requestKey","body")))
operation("/v1/inbox/list","post","listInboxMessages","InboxMessages",obj(route))
operation("/v1/inbox/ack","post","ackInboxMessage","InboxReceipt",obj({**route,"messageRef":meaningful(128)},("routeRef","messageRef")))
routeFields={"routeRef":text,"agentRef":text,"kind":{"enum":["agent","thread"]},"label":text,"expiresAt":{"type":"string","format":"date-time"}}
resultTypes["InboxRoutes"]=obj({"routes":{"type":"array","maxItems":100,"items":obj(routeFields,routeFields)}},("routes",))
operation("/v1/inbox/routes","get","listInboxRoutes","InboxRoutes",parameters=[{"name":"after","in":"query","required":False,"schema":meaningful(128)}])
operation("/v1/inbox/receipt","post","getInboxReceipt","InboxReceipt",obj({"messageRef":meaningful(128)},("messageRef",)))
doc={"openapi":"3.1.0","info":{"title":"8i Product Core API","version":"0.1.0","description":"Independent product runtime. MCP is an adapter. Native session presence is product-owned. No federation or host control endpoints are claimed."},"servers":[{"url":"/"}],"security":[{"bearerAuth":[]}],"paths":paths,"components":{"securitySchemes":{"bearerAuth":{"type":"http","scheme":"bearer"}},"schemas":{"Error":error,**resultTypes}},"x-coverage-gaps":["production OIDC and deployment","Agenttown and Stalwart managed adapters","legacy customer Catalog import and schema composition","arbitrary upstream authentication modes","MCP transport operation correlation"]}
doc['x-upstream-binding-policy']={"ownerOrganization":"must match published owner","allowedTools":"nonempty exact customer-owned upstream name allowlist","minimumRole":{"enum":["viewer","operator","admin"],"default":"operator","authority":"customer custody only; publication/arguments/readOnlyHint cannot override"}}
resultTypes['Connection']=obj({'connectionRef':text,'credentialRef':text,'accountId':text,'state':{'enum':['Ready','Revoked','ReauthorizationRequired']},'scopes':{'type':'array','items':text},'expiresAt':{'type':'string','format':'date-time'}},('connectionRef','credentialRef','accountId','state','scopes','expiresAt'))
resultTypes['Connections']=obj({'connections':{'type':'array','items':ref('Connection')}},('connections',))
resultTypes['RevokedConnection']=obj({'connectionRef':text,'state':{'const':'Revoked'}},('connectionRef','state'))
doc['components']['schemas'].update(resultTypes)
operation('/v1/connections','post','registerConnection','Connection',obj({'credentialRef':nonempty,'scopes':{'type':'array','minItems':1,'items':text}},('credentialRef','scopes')))
operation('/v1/connections','get','listConnections','Connections')
operation('/v1/connections/revoke','post','revokeConnection','RevokedConnection',obj({'connectionRef':nonempty},('connectionRef',)))
import yaml
meta=yaml.safe_load((ROOT/'contracts/meta.openapi.yaml').read_text())
assert not set(meta['components']['schemas']).intersection(doc['components']['schemas'])
doc['components']['schemas'].update(meta['components']['schemas'])
doc['components']['responses']=meta['components']['responses']
doc['paths'].update(meta['paths'])
doc['x-meta-profile']=meta['x-meta-profile']
output=json.dumps(doc,indent=2)+'\n'
# The product mounts adapter successes unchanged, while product boundary errors
# use the same durable operation/error envelope as core.
adapter=json.loads((ROOT.parent/'stalwart-adapter/openapi.json').read_text())
adapter['servers']=[{'url':'/'}]
adapter.setdefault('components',{}).setdefault('schemas',{})['ProductError']=error
for path,methods in adapter['paths'].items():
 for method,op in methods.items():
  for code in ('400','401','403','404','405','409','500','502','503'):
   op.setdefault('responses',{})[code]={'description':'Product boundary error; inspect operationId and error code','content':{'application/json':{'schema':{'$ref':'#/components/schemas/ProductError'}}}}
  for response in op['responses'].values():response.setdefault('headers',{})['X-Operation-ID']={'schema':{'type':'string','pattern':'^op_[a-f0-9]{32}$'},'description':'Product operation lookup link'}
adapterOutput=json.dumps(adapter,indent=2)+'\n'

if __name__=='__main__':
 import sys
 if '--check' in sys.argv:assert (ROOT/'openapi.json').read_text()==output
 else:(ROOT/'openapi.json').write_text(output)
 if '--check' in sys.argv:assert (ROOT/'stalwart-openapi.json').read_text()==adapterOutput
 else:(ROOT/'stalwart-openapi.json').write_text(adapterOutput)
