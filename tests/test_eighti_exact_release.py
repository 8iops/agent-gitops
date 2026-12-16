import copy
import importlib.util
from pathlib import Path
import pytest

ROOT=Path(__file__).resolve().parents[1]
def module():
 spec=importlib.util.spec_from_file_location('eighti_runtime',ROOT/'operations/releases/eighti_runtime.py');m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m);return m

def test_customer_release_is_exact_and_credential_free():
 m=module();objects,contract=m.render('ghcr.io/8iops/8i-runtime@sha256:'+'a'*64,'b'*40)
 assert {x['kind'] for x in objects}=={'Deployment','Service','ServiceAccount','HTTPRoute'}
 assert all(x['metadata']=={'name':'eighti-runtime','namespace':'tenant-infrastructure'} for x in objects if x['kind']!='HTTPRoute')
 dep=next(x for x in objects if x['kind']=='Deployment');pod=dep['spec']['template']['spec'];assert pod['automountServiceAccountToken'] is False
 assert pod['nodeSelector']=={'kubernetes.io/arch':'amd64'}
 env=pod['containers'][0]['env'];assert env[0]['valueFrom']['secretKeyRef']=={'name':'mcp-catalog-database','key':'MCP_CATALOG_DATABASE_URL'}
 values={x['name']:x.get('value') for x in env}
 assert values['EIGHTI_PUBLIC_ORIGIN']+'/login/callback'=='https://eighti.service.re8ch.com/login/callback'
 assert values['EIGHTI_USERHUB_CLIENT_ID']==m.CUSTOMER['publicClientID']
 assert not any('CLIENT_SECRET' in key for key in values)
 assert not any(x.get('name','').startswith(('IDENTITY_SERVICE','TENANT_')) for x in env)
 assert {x['name']:x.get('value') for x in env}['EIGHTI_ORGANIZATION_RESOLVER']==m.CUSTOMER['resolver']
 assert m.CUSTOMER['resolver']=='https://db-rw.re8ch.com/identity/rest/v1/rpc/my_tenant_runtime_contexts'
 assert all('tenant-mcp' not in str(x) for x in objects)
 assert contract['spec']['authorization']['objectNames']==['eighti-runtime']
 assert 'forceConflictObjects' not in contract['spec']['authorization']
 assert contract['spec']['lifecycle']['prune'] is True

def test_bundle_compiles_using_the_existing_validator():
 import yaml
 from operations.releases import unified_bundle
 m=module();objects,c=m.render('ghcr.io/8iops/8i-runtime@sha256:'+'a'*64,'b'*40)
 archive,meta=unified_bundle.compile_bundle(c,yaml.safe_dump_all(objects).encode())
 assert archive and len(meta['inventory'])==4
 for field,value in [('namespace','foreign'),('name','tenant-api')]:
  bad=copy.deepcopy(objects);bad[0]['metadata'][field]=value
  with pytest.raises(ValueError):unified_bundle.compile_bundle(c,yaml.safe_dump_all(bad).encode())

@pytest.mark.parametrize('image,revision',[
 ('ghcr.io/8iops/8i-runtime:latest','b'*40),('ghcr.io/8iops/8i-runtime@sha256:'+'0'*64,'b'*40),('registry.re8ch.com/tenant-mcp@sha256:'+'a'*64,'b'*40),('ghcr.io/8iops/8i-runtime@sha256:'+'a'*64,'0'*40)])
def test_unpublished_or_host_runtime_refused(image,revision):
 with pytest.raises(ValueError):module().render(image,revision)


def test_installation_only_receives_its_dedicated_rotating_projection():
 import json
 m=module()
 objects,_=m.render('ghcr.io/8iops/8i-runtime@sha256:'+'a'*64,'b'*40)
 pod=next(x for x in objects if x['kind']=='Deployment')['spec']['template']['spec']
 container,=pod['containers']
 auth=json.loads(next(e['value'] for e in container['env'] if e['name']=='EIGHTI_INSTALLATION_AUTHORITY'))
 assert auth['installation']==pod['serviceAccountName']=='eighti-runtime'
 assert auth['endpoint']=='https://auth-origin.re8ch.com/internal/v1/installation/identity'
 assert auth['issuer']=='https://kubernetes.default.svc.cluster.local'
 assert auth['organization']=='re8ch'
 assert pod['volumes']==[{'name':'installation-identity','projected':{'defaultMode':0o400,'sources':[
  {'serviceAccountToken':{'audience':'urn:biziops:installation:identity:re8ch:eighti-runtime','expirationSeconds':3600,'path':'token'}}]}}]
 assert container['volumeMounts']==[{'name':'installation-identity','mountPath':'/var/run/eighti/identity','readOnly':True}]
