#!/usr/bin/env python3
"""Exact customer authority candidate; this generator never calls the cluster."""
import argparse,hashlib,json
from pathlib import Path
import yaml
ROOT=Path(__file__).resolve().parents[4]
HERE=Path(__file__).parent
SOURCE=ROOT/'releases/agent-runtime-domain-mail-system/resources.yaml'
PLURAL={'Deployment':'deployments','StatefulSet':'statefulsets','CronJob':'cronjobs','ConfigMap':'configmaps','PersistentVolumeClaim':'persistentvolumeclaims','ServiceAccount':'serviceaccounts','Service':'services','Certificate':'certificates','Issuer':'issuers','HTTPRoute':'httproutes','TCPRoute':'tcproutes','Ingress':'ingresses','ReferenceGrant':'referencegrants','VMServiceScrape':'vmservicescrapes'}
STOP={'Deployment','StatefulSet','CronJob','Service','HTTPRoute','TCPRoute','Ingress'}
GROUP='re8ch:release-executor:agent-runtime'
NAME='agent-runtime-stalwart-lifecycle'
RELEASE='agent-runtime-domain-mail-system'
STATE='ssa-state-'+RELEASE

def generate():
 objects=[o for o in yaml.safe_load_all(SOURCE.read_text()) if o]
 buckets={};entries=[];stops=[]
 for o in objects:
  m=o['metadata'];assert m['namespace']=='mail-system' and o['kind'] in PLURAL
  group=o['apiVersion'].split('/')[0] if '/' in o['apiVersion'] else ''
  key=(group,PLURAL[o['kind']]);buckets.setdefault(key,[]).append(m['name'])
  identity='/'.join([group or 'core',o['kind'],'mail-system',m['name']]);entries.append(identity)
  if o['kind'] in STOP:stops.append(identity)
 assert len(entries)==len(set(entries))==52
 rules=[{'apiGroups':[''],'resources':['configmaps'],'resourceNames':[STATE],'verbs':['get','patch','update']}]
 for (group,resource),names in sorted(buckets.items()):
  rules.append({'apiGroups':[group],'resources':[resource],'verbs':['create']})
  rules.append({'apiGroups':[group],'resources':[resource],'resourceNames':sorted(names),'verbs':['get','patch','update']})
  deleted=sorted(o['metadata']['name'] for o in objects if o['kind'] in STOP and PLURAL[o['kind']]==resource and (o['apiVersion'].split('/')[0] if '/' in o['apiVersion'] else '')==group)
  if deleted:rules.append({'apiGroups':[group],'resources':[resource],'resourceNames':deleted,'verbs':['delete']})
 role={'apiVersion':'rbac.authorization.k8s.io/v1','kind':'Role','metadata':{'name':NAME,'namespace':'mail-system'},'rules':rules}
 binding={'apiVersion':'rbac.authorization.k8s.io/v1','kind':'RoleBinding','metadata':{'name':NAME,'namespace':'mail-system'},'roleRef':{'apiGroup':'rbac.authorization.k8s.io','kind':'Role','name':NAME},'subjects':[{'apiGroup':'rbac.authorization.k8s.io','kind':'Group','name':GROUP}]}
 allowed=json.dumps(sorted(entries),separators=(',',':'));deleted=json.dumps(sorted(stops),separators=(',',':'))
 identity="(request.resource.group == '' ? 'core' : request.resource.group) + '/' + request.kind.kind + '/' + request.namespace + '/' + request.name"
 policy={'apiVersion':'admissionregistration.k8s.io/v1','kind':'ValidatingAdmissionPolicy','metadata':{'name':'eighti-stalwart-exact-lifecycle'},'spec':{'failurePolicy':'Fail','matchConstraints':{'resourceRules':[{'apiGroups':['*'],'apiVersions':['*'],'operations':['CREATE','UPDATE','DELETE'],'resources':['*'],'scope':'Namespaced'}]},'matchConditions':[{'name':'exact-customer-writer','expression':"request.namespace == 'mail-system' && '"+GROUP+"' in request.userInfo.groups"}],'variables':[{'name':'target','expression':identity}],'validations':[
  {'expression':"request.subResource == '' && (variables.target in "+allowed+" || (request.kind.kind == 'ConfigMap' && request.name == '"+STATE+"' && request.operation == 'UPDATE'))",'message':'only the reviewed 52 product identities or existing accepted-state update are authorized'},
  {'expression':"request.operation == 'DELETE' || request.name == '"+STATE+"' || (object.metadata.namespace == request.namespace && object.metadata.name == request.name && has(object.metadata.annotations) && object.metadata.annotations['delivery.re8ch.com/release-id'] == '"+RELEASE+"')",'message':'product writes must retain the exact accepted release identity'},
  {'expression':"request.operation != 'DELETE' || (variables.target in "+deleted+" && oldObject != null && has(request.options.preconditions) && request.options.preconditions.uid == oldObject.metadata.uid && request.options.preconditions.resourceVersion == oldObject.metadata.resourceVersion)",'message':'only stop objects may be deleted, with native UID and resourceVersion preconditions'}]}}
 admission_binding={'apiVersion':'admissionregistration.k8s.io/v1','kind':'ValidatingAdmissionPolicyBinding','metadata':{'name':'eighti-stalwart-exact-lifecycle'},'spec':{'policyName':'eighti-stalwart-exact-lifecycle','validationActions':['Deny']}}
 lock={'sourcePath':str(SOURCE.relative_to(ROOT)),'sourceSHA256':hashlib.sha256(SOURCE.read_bytes()).hexdigest(),'inventory':sorted(entries),'deleteAllowlist':sorted(stops),'retainedInventory':sorted(set(entries)-set(stops)),'activation':'candidate-only; platform prerequisite grant and signed release/adoption required'}
 return [policy,admission_binding,role,binding],lock
if __name__=='__main__':
 parser=argparse.ArgumentParser();parser.add_argument('--check',action='store_true');args=parser.parse_args();objects,lock=generate()
 for name,data in [('bootstrap-candidate.yaml',yaml.safe_dump_all(objects,sort_keys=False)),('inventory-lock.json',json.dumps(lock,indent=2)+'\n')]:
  p=HERE/name
  if args.check:assert p.read_text()==data,name+' differs from canonical source'
  else:p.write_text(data)
