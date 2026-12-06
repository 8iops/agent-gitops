#!/usr/bin/env python3
"""Isolated customer acceptance harness, not a production infrastructure product.

Prerequisites are standard Kind/Postgres/OIDC customer infrastructure. Runtime
lifecycle is invoked through the actual native Rust executable, never simulated.
Only the dedicated loopback Kind/context below is accepted. Secret bodies and
credential values are never written into command receipts or printed.
"""
import argparse
import datetime as dt
import hashlib
import json
import os
from pathlib import Path
import secrets
import subprocess
import sys
import time
from types import SimpleNamespace
from urllib.parse import urlparse
from kubernetes import client, config

ROOT=Path(__file__).resolve().parents[3]
CONTEXT='kind-eighti-customer-acceptance'
NS='eighti-acceptance';SYSTEM='eighti-customer-system';INSTALL='independent-704'
PGIMAGE='postgres@sha256:10a5c69a83035ab5239f5620d708520e8b28f5aa1f2b20143e6024532edadfb5'
LABELS={'products.8iops.com/fixture':'eighti-independent-customer'}

def write(path,value):
 path.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
 data=json.dumps(value,indent=2)+'\n'
 fd=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_TRUNC,0o600)
 with os.fdopen(fd,'w') as f:f.write(data)
 os.chmod(path,0o600)

def connection(kubeconfig):
 config.load_kube_config(str(kubeconfig),context=CONTEXT)
 c=client.Configuration.get_default_copy();u=urlparse(c.host)
 if u.scheme!='https' or u.hostname!='127.0.0.1' or u.port!=19443:raise RuntimeError('only the explicit isolated Kind API is allowed')
 v=client.CoreV1Api();nodes=v.list_node().items
 if len(nodes)!=1 or nodes[0].metadata.name!='eighti-customer-acceptance-control-plane' or nodes[0].status.node_info.architecture!='arm64':raise RuntimeError('isolated native arm64 fixture target differs')
 return v,client.AppsV1Api()

def receipt(folder,action,kind,name,result):
 # Deliberately metadata-only, especially for Secret creation/read-back.
 write(folder/f'{len(list(folder.glob("bootstrap-*.json"))):02d}-bootstrap-{action}-{kind}-{name}.json',{'action':action,'kind':kind,'name':name,'uid':result.metadata.uid,'resourceVersion':result.metadata.resource_version,'time':dt.datetime.now(dt.timezone.utc).isoformat(),'secretMaterialRetained':False})

def secret_metadata(v, namespace, name):
 value=v.api_client.call_api(f'/api/v1/namespaces/{namespace}/secrets/{name}','GET',header_params={'Accept':'application/json;as=PartialObjectMetadata;g=meta.k8s.io;v=v1'},response_type='object',auth_settings=['BearerToken'],_return_http_data_only=True)
 if value.get('kind')!='PartialObjectMetadata' or 'data' in value:raise RuntimeError('server did not honor metadata-only custody read')
 m=value['metadata'];return SimpleNamespace(metadata=client.V1ObjectMeta(name=m['name'],uid=m['uid'],resource_version=m['resourceVersion'],labels=m.get('labels',{})))

def ensure(v,folder,kind,namespace,name,body):
 read={'Namespace':lambda:v.read_namespace(name),'ConfigMap':lambda:v.read_namespaced_config_map(name,namespace),'Lease':lambda:client.CoordinationV1Api().read_namespaced_lease(name,namespace),'Secret':lambda:secret_metadata(v,namespace,name),'PersistentVolumeClaim':lambda:v.read_namespaced_persistent_volume_claim(name,namespace),'Service':lambda:v.read_namespaced_service(name,namespace),'StatefulSet':lambda:client.AppsV1Api().read_namespaced_stateful_set(name,namespace)}[kind]
 try:
  existing=read()
  if (existing.metadata.labels or {}).get('products.8iops.com/fixture')!=LABELS['products.8iops.com/fixture']:raise RuntimeError('existing unowned customer fixture refused')
  return existing
 except client.ApiException as e:
  if e.status!=404:raise RuntimeError('customer fixture read failed') from None
 create={'Namespace':lambda:v.create_namespace(body),'ConfigMap':lambda:v.create_namespaced_config_map(namespace,body),'Lease':lambda:client.CoordinationV1Api().create_namespaced_lease(namespace,body),'Secret':lambda:v.create_namespaced_secret(namespace,body),'PersistentVolumeClaim':lambda:v.create_namespaced_persistent_volume_claim(namespace,body),'Service':lambda:v.create_namespaced_service(namespace,body),'StatefulSet':lambda:client.AppsV1Api().create_namespaced_stateful_set(namespace,body)}[kind]
 try:result=create()
 except client.ApiException:raise RuntimeError('customer fixture creation failed; inspect exact named object before another invocation') from None
 receipt(folder,'create',kind,name,result);return result

def meta(name,namespace=None):return {'name':name,**({'namespace':namespace} if namespace else {}),'labels':LABELS}

def bootstrap(args):
 v,apps=connection(args.kubeconfig);folder=args.folder;folder.mkdir(mode=0o700,parents=True,exist_ok=True)
 for ns in [SYSTEM,NS]:ensure(v,folder,'Namespace',None,ns,{'apiVersion':'v1','kind':'Namespace','metadata':meta(ns)})
 cluster=v.read_namespace('kube-system').metadata.uid;namespace=v.read_namespace(NS).metadata.uid
 cm=ensure(v,folder,'ConfigMap',NS,'installation',{'apiVersion':'v1','kind':'ConfigMap','metadata':meta('installation',NS)})
 lease=ensure(v,folder,'Lease',NS,'product-lock',{'apiVersion':'coordination.k8s.io/v1','kind':'Lease','metadata':{**meta('product-lock',NS),'annotations':{'products.8iops.com/target-uid':cluster}},'spec':{'leaseDurationSeconds':60}})
 identity={'namespace':NS,'namespaceUID':namespace,'clusterUID':cluster,'recordName':'installation','recordUID':cm.metadata.uid,'leaseName':'product-lock','leaseUID':lease.metadata.uid,'installationId':INSTALL}
 write(folder/'identity.json',identity)
 # A preexisting credential Secret is reused without fetching or printing its data.
 try:secret_metadata(v,SYSTEM,'postgres-bootstrap');new=False
 except client.ApiException as e:
  if e.status!=404:raise RuntimeError('bootstrap credential metadata read failed') from None
  new=True
 if new:
  admin=secrets.token_hex(24);runtime=secrets.token_hex(24);migration=secrets.token_hex(24)
  sql=f"CREATE ROLE eighti_owner NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS;\nCREATE ROLE eighti_migrator LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS PASSWORD '{migration}';\nCREATE ROLE eighti_runtime LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS PASSWORD '{runtime}';\nGRANT eighti_owner TO eighti_migrator WITH ADMIN FALSE, INHERIT FALSE, SET TRUE;\nCREATE SCHEMA eighti AUTHORIZATION eighti_owner;\nGRANT CREATE ON DATABASE eighti_customer TO eighti_owner;\nSET ROLE eighti_owner;\n"
  for migration_file in ['001_product.sql','002_presence.sql','003_catalog.sql']:sql+=(ROOT/'runtime/8i/migrations'/migration_file).read_text()+'\n'
  sql+='\nRESET ROLE;\nREVOKE CREATE ON DATABASE eighti_customer FROM eighti_owner;\nREVOKE ALL ON SCHEMA eighti FROM PUBLIC;\nGRANT USAGE ON SCHEMA eighti TO eighti_runtime;\nGRANT SELECT,INSERT,UPDATE,DELETE ON ALL TABLES IN SCHEMA eighti TO eighti_runtime;\nALTER DEFAULT PRIVILEGES FOR ROLE eighti_owner IN SCHEMA eighti GRANT SELECT,INSERT,UPDATE,DELETE ON TABLES TO eighti_runtime;\n'
  ensure(v,folder,'Secret',SYSTEM,'postgres-bootstrap',{'apiVersion':'v1','kind':'Secret','metadata':meta('postgres-bootstrap',SYSTEM),'type':'Opaque','stringData':{'admin-password':admin,'migration-password':migration,'runtime-password':runtime,'bootstrap.sql':sql}})
  ensure(v,folder,'Secret',NS,'product-database',{'apiVersion':'v1','kind':'Secret','metadata':meta('product-database',NS),'type':'Opaque','stringData':{'dsn':f'postgres://eighti_runtime:{runtime}@postgres.{SYSTEM}.svc:5432/eighti_customer?sslmode=disable'}})
 else:
  # No stored credential is re-exported to reconstruct missing external custody.
  try:secret_metadata(v,NS,'product-database')
  except client.ApiException:raise RuntimeError('partial external DB custody; investigate rather than copying secret values') from None
 ca=args.ca_file.read_text()
 ensure(v,folder,'Secret',NS,'customer-identity-ca',{'apiVersion':'v1','kind':'Secret','metadata':meta('customer-identity-ca',NS),'type':'Opaque','stringData':{'ca.pem':ca}})
 ensure(v,folder,'Service',SYSTEM,'postgres',{'apiVersion':'v1','kind':'Service','metadata':meta('postgres',SYSTEM),'spec':{'clusterIP':'None','selector':{'app':'eighti-postgres-fixture'},'ports':[{'name':'postgres','port':5432,'targetPort':5432}]}})
 ensure(v,folder,'Service',NS,'eighti-customer-access',{'apiVersion':'v1','kind':'Service','metadata':meta('eighti-customer-access',NS),'spec':{'type':'NodePort','selector':{'app.kubernetes.io/name':'8i','app.kubernetes.io/instance':INSTALL},'ports':[{'name':'http','port':8080,'targetPort':8080,'nodePort':30080}]}})
 ensure(v,folder,'PersistentVolumeClaim',SYSTEM,'postgres-data',{'apiVersion':'v1','kind':'PersistentVolumeClaim','metadata':meta('postgres-data',SYSTEM),'spec':{'accessModes':['ReadWriteOnce'],'resources':{'requests':{'storage':'256Mi'}}}})
 ensure(v,folder,'StatefulSet',SYSTEM,'postgres',{'apiVersion':'apps/v1','kind':'StatefulSet','metadata':meta('postgres',SYSTEM),'spec':{'serviceName':'postgres','replicas':1,'selector':{'matchLabels':{'app':'eighti-postgres-fixture'}},'template':{'metadata':{'labels':{'app':'eighti-postgres-fixture'}},'spec':{'automountServiceAccountToken':False,'containers':[{'name':'postgres','image':PGIMAGE,'env':[{'name':'POSTGRES_DB','value':'eighti_customer'},{'name':'POSTGRES_PASSWORD','valueFrom':{'secretKeyRef':{'name':'postgres-bootstrap','key':'admin-password'}}}],'ports':[{'containerPort':5432}],'readinessProbe':{'exec':{'command':['pg_isready','-U','postgres','-d','eighti_customer']},'periodSeconds':2},'resources':{'requests':{'cpu':'25m','memory':'128Mi'},'limits':{'cpu':'500m','memory':'384Mi'}},'volumeMounts':[{'name':'data','mountPath':'/var/lib/postgresql'},{'name':'init','mountPath':'/docker-entrypoint-initdb.d','readOnly':True}]}],'volumes':[{'name':'data','persistentVolumeClaim':{'claimName':'postgres-data'}},{'name':'init','secret':{'secretName':'postgres-bootstrap','items':[{'key':'bootstrap.sql','path':'00-eighti.sql'}]}}]}}}})
 print(json.dumps({'namespace':NS,'systemNamespace':SYSTEM,'identityFile':str(folder/'identity.json'),'postgresPod':'postgres-0','databaseSecretRef':{'name':'product-database','key':'dsn'},'caSecretRef':{'name':'customer-identity-ca','key':'ca.pem'},'credentialsReturned':False,'runtimeInstalled':False}))

def repair_initial_schema(args):
 """Repair the recorded initial fixture-only owner CREATE prerequisite failure.
 Canonical migrations remain byte-for-byte and no data/PVC is dropped.
 """
 v,apps=connection(args.kubeconfig);folder=args.folder
 files={name:(ROOT/'runtime/8i/migrations'/name).read_text() for name in ['001_product.sql','002_presence.sql']}
 files['grant.sql']='GRANT CREATE ON DATABASE eighti_customer TO eighti_owner;'
 files['finish.sql']='REVOKE ALL ON SCHEMA eighti FROM PUBLIC; GRANT USAGE ON SCHEMA eighti TO eighti_runtime; GRANT SELECT,INSERT,UPDATE,DELETE ON ALL TABLES IN SCHEMA eighti TO eighti_runtime; ALTER DEFAULT PRIVILEGES FOR ROLE eighti_owner IN SCHEMA eighti GRANT SELECT,INSERT,UPDATE,DELETE ON TABLES TO eighti_runtime;'
 files['cleanup.sql']="REVOKE CREATE ON DATABASE eighti_customer FROM eighti_owner; SELECT jsonb_build_object('runtimeRoleSafe',NOT (rolsuper OR rolcreatedb OR rolcreaterole OR rolreplication OR rolbypassrls),'runtimeSchemaCreate',has_schema_privilege('eighti_runtime','eighti','CREATE'),'ownerDatabaseCreate',has_database_privilege('eighti_owner','eighti_customer','CREATE'),'productTableCount',(SELECT count(*) FROM pg_tables WHERE schemaname='eighti'),'presenceColumns',(SELECT count(*) FROM information_schema.columns WHERE table_schema='eighti' AND table_name='agent_sessions' AND column_name IN ('reported_state','status_started_at'))) FROM pg_roles WHERE rolname='eighti_runtime';"
 ensure(v,folder,'ConfigMap',SYSTEM,'schema-initial-repair',{'apiVersion':'v1','kind':'ConfigMap','metadata':meta('schema-initial-repair',SYSTEM),'data':files})
 script='set -eu\ncleanup(){ code=$?; psql -X -v ON_ERROR_STOP=1 -f /sql/cleanup.sql || exit 1; exit "$code"; }\ntrap cleanup EXIT\npsql -X -v ON_ERROR_STOP=1 -f /sql/grant.sql\nPGOPTIONS="-c role=eighti_owner" psql -X -v ON_ERROR_STOP=1 -f /sql/001_product.sql\nPGOPTIONS="-c role=eighti_owner" psql -X -v ON_ERROR_STOP=1 -f /sql/002_presence.sql\npsql -X -v ON_ERROR_STOP=1 -f /sql/finish.sql\n'
 job={'apiVersion':'batch/v1','kind':'Job','metadata':meta('schema-initial-repair',SYSTEM),'spec':{'backoffLimit':0,'activeDeadlineSeconds':90,'template':{'metadata':{'labels':LABELS},'spec':{'restartPolicy':'Never','automountServiceAccountToken':False,'containers':[{'name':'migration','image':PGIMAGE,'command':['sh','-ec',script],'env':[{'name':'PGHOST','value':f'postgres.{SYSTEM}.svc'},{'name':'PGUSER','value':'postgres'},{'name':'PGDATABASE','value':'eighti_customer'},{'name':'PGPASSWORD','valueFrom':{'secretKeyRef':{'name':'postgres-bootstrap','key':'admin-password'}}}],'volumeMounts':[{'name':'sql','mountPath':'/sql','readOnly':True}]}],'volumes':[{'name':'sql','configMap':{'name':'schema-initial-repair'}}]}}}}
 batch=client.BatchV1Api()
 try:obj=batch.read_namespaced_job('schema-initial-repair',SYSTEM)
 except client.ApiException as e:
  if e.status!=404:raise RuntimeError('schema repair observation failed') from None
  obj=batch.create_namespaced_job(SYSTEM,job);receipt(folder,'create','Job','schema-initial-repair',obj)
 print(json.dumps({'migrationJob':'schema-initial-repair','namespace':SYSTEM,'dataDropped':False,'credentialsReturned':False}))

def prepare(args):
 import importlib.util, shutil
 v,apps=connection(args.kubeconfig);folder=args.folder;identity=json.loads((folder/'identity.json').read_text())
 if v.read_namespace(NS).metadata.uid!=identity['namespaceUID'] or v.read_namespace('kube-system').metadata.uid!=identity['clusterUID']:raise RuntimeError('candidate target changed')
 proof=json.loads((args.proof_dir/'attestation-verification.json').read_text())[0]['verificationResult'];cert=proof['signature']['certificate'];platforms=json.loads((args.proof_dir/'8i-runtime-platforms.json').read_text());image=platforms['image'];subject=image.split('@')[1]
 if cert['subjectAlternativeName']!='https://github.com/8iops/agent-gitops/.github/workflows/8i-runtime-release.yml@refs/heads/main' or cert['runnerEnvironment']!='github-hosted' or cert['sourceRepositoryRef']!='refs/heads/main':raise RuntimeError('reviewed publisher proof differs')
 if not any(v['digest'].get('sha256')==subject.removeprefix('sha256:') for v in proof['statement']['subject']):raise RuntimeError('verified subject differs')
 for arch in ['amd64','arm64']:
  config_doc=json.loads((args.proof_dir/f'{arch}-config.json').read_text())
  if config_doc['architecture']!=arch or config_doc['os']!='linux' or config_doc['config']['User']!='65532:65532':raise RuntimeError('published child platform differs')
 artifact={'image':image,'producerRepository':'8iops/agent-gitops','sourceRevision':cert['sourceRepositoryDigest']}
 lock=json.loads((ROOT/'modules/8i/runtime.lock.json').read_text());lock['runtimeArtifact']=artifact
 lock['artifactVerification'].update({'verified':True,'subjectDigest':subject,'sourceRevision':cert['sourceRepositoryDigest'],'verificationReceiptSHA256':hashlib.sha256((args.proof_dir/'attestation-verification.json').read_bytes()).hexdigest()})
 lock['installationProfiles']['core']['supportedPlatforms']=platforms['supportedPlatforms']
 lock['candidateTarget']={'stage':'isolated-platform-acceptance','clusterUID':identity['clusterUID'],'namespace':NS,'namespaceUID':identity['namespaceUID'],'businessVerified':False,'productionPromotionPermitted':False}
 lock['platformAcceptance']='pending actual isolated native arm64 lifecycle; no main qualification promotion'
 binding={'apiVersion':'products.8iops.com/v1alpha1','kind':'CustomerInstallation','spec':{'installationId':INSTALL,'installationProfile':'core','targetPlatform':'linux/arm64','target':{'clusterRef':CONTEXT,'clusterIdentityDigest':'sha256:'+hashlib.sha256(identity['clusterUID'].encode()).hexdigest()},'namespace':NS,'runtimeArtifact':artifact,'identity':{'issuer':'https://identity.127.0.0.1.sslip.io:18443/realms/eighti-independent','audience':'eighti','organizationResolver':'https://resolver.127.0.0.1.sslip.io:18444/organization','organizationResolverMode':'json','caSecretRef':{'name':'customer-identity-ca','key':'ca.pem'}},'databaseSecretRef':{'name':'product-database','key':'dsn'},'publicOrigin':args.public_origin,'resources':{'requests':{'cpu':'50m','memory':'96Mi'},'limits':{'cpu':'500m','memory':'256Mi'}},'retainedReferences':[]}}
 write(folder/'runtime.lock.json',lock);write(folder/'binding.json',binding)
 private_product=folder/'product';private_product.mkdir(mode=0o700,exist_ok=True);shutil.copyfile(ROOT/'modules/8i/installation.schema.json',private_product/'installation.schema.json');write(private_product/'runtime.lock.json',lock)
 spec=importlib.util.spec_from_file_location('customer_renderer',ROOT/'operations/modules/render_installation.py');renderer=importlib.util.module_from_spec(spec);spec.loader.exec_module(renderer);renderer.PRODUCT=private_product
 package=renderer.render(binding)
 if not package['installation']['activationPermitted'] or package['installation']['businessVerified']:raise RuntimeError('candidate render is not safely installable')
 write(folder/'package.json',package)
 print(json.dumps({'candidateImage':image,'targetPlatform':'linux/arm64','installationPermitted':True,'businessVerified':False,'scope':'exact dedicated Kind UID and namespace only; main lock unchanged'}))

def native(args):
 # Inspectable exact native executable invocation; no shell or credential argument.
 connection(args.kubeconfig)
 identity=args.folder/'identity.json';package=args.folder/'package.json';lock=args.folder/'runtime.lock.json'
 base=[str(args.cli),'--kubeconfig',str(args.kubeconfig),'--context',CONTEXT,'--identity',str(identity),'--package',str(package),'--runtime-lock',str(lock)]
 command=[base[0],args.native_action,*base[1:]]
 if args.native_action=='plan':command+=['--action',args.lifecycle]
 else:command+=['--expect-plan',args.expect_plan,'--approve']
 start=dt.datetime.now(dt.timezone.utc).isoformat();result=subprocess.run(command,capture_output=True,text=True)
 record={'argv':command,'start':start,'end':dt.datetime.now(dt.timezone.utc).isoformat(),'exitCode':result.returncode,'stdout':result.stdout,'stderr':result.stderr}
 write(args.folder/f'native-{args.native_action}-{time.time_ns()}.json',record)
 if result.returncode:raise RuntimeError('native lifecycle failed; inspect its private exact receipt')
 print(result.stdout,end='')

def main():
 p=argparse.ArgumentParser();p.add_argument('action',choices=['bootstrap','native','repair-initial-schema','prepare']);p.add_argument('--kubeconfig',type=Path,required=True);p.add_argument('--folder',type=Path,required=True);p.add_argument('--ca-file',type=Path);p.add_argument('--cli',type=Path);p.add_argument('--proof-dir',type=Path);p.add_argument('--public-origin',choices=['https://resolver.127.0.0.1.sslip.io:18445'],default='https://resolver.127.0.0.1.sslip.io:18445');p.add_argument('--native-action',choices=['plan','install','reconcile','revoke']);p.add_argument('--lifecycle',choices=['install','reconcile','revoke']);p.add_argument('--expect-plan');a=p.parse_args()
 if a.action=='bootstrap':bootstrap(a)
 elif a.action=='repair-initial-schema':repair_initial_schema(a)
 elif a.action=='prepare':prepare(a)
 else:native(a)
if __name__=='__main__':main()
