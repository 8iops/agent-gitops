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


def test_customer_directory_bindings_and_public_keys():
 import json
 m=module()
 args=('ghcr.io/8iops/8i-runtime@sha256:'+'a'*64,'b'*40)
 key=dict(kty='RSA',kid='fixture',alg='RS256',use='sig',e='AQAB',n='_'*342)
 pins=dict(Binding='toolbind_'+'a'*32,CatalogBinding='toolbind_'+'b'*32,JWKS={'keys':[key]})
 def env(p):
  items,_=m.render(*args,directory=p)
  return {e['name']:e.get('value') for e in items[1]['spec']['template']['spec']['containers'][0]['env']}
 name='EIGHTI_DIRECTORY_AUTHORITY'
 assert name not in env(None)
 auth=json.loads(env(pins)[name])
 assert auth['Owner']==auth['Tenant']=='8iops'
 assert auth['Audience']=='https://eighti.service.re8ch.com'
 assert auth['Issuer']=='https://tools.service.re8ch.com/invocation'
 assert all(auth[k]==v for k,v in pins.items())
 buyer=dict(Tenant='re8ch',Binding='toolbind_'+'c'*32,CatalogBinding='toolbind_'+'d'*32)
 assert 'Consumers' not in auth
 assert json.loads(env(dict(pins,Consumers=[buyer]))[name])==dict(auth,Consumers=[buyer])
 for bad in ([],[buyer,buyer],[None],None,[dict(buyer,Tenant='admin')],[dict(buyer,Scope='write')],
             [dict(buyer,Binding=pins['CatalogBinding'])],[dict(buyer,CatalogBinding=buyer['Binding'])],
             [dict(buyer,Binding='')],[dict(buyer,Binding=[])],[{'Tenant':'re8ch'}]):
  with pytest.raises(ValueError):env(dict(pins,Consumers=bad))
 for bad in [dict(pins,Tenant='re8ch'),dict(pins,CatalogBinding=pins['Binding']),dict(pins,Binding=''),
             *[dict(pins,JWKS={'keys':keys}) for keys in [[],[key,key],[dict(key,d='private')],[dict(key,n='AQAB')],[dict(key,alg='none')]]]]:
  with pytest.raises(ValueError):env(bad)


def test_mcp_opt_in_only_adds_one_loopback_switch_with_installed_grants():
 import json
 m=module()
 args=('ghcr.io/8iops/8i-runtime@sha256:'+'a'*64,'b'*40)
 pins=json.loads((ROOT/'operations/catalog-directory/re8ch-bindings.json').read_text())
 enabled,contract=m.render(*args,directory=pins)
 def container(objects):
  return objects[1]['spec']['template']['spec']['containers'][0]
 assert container(enabled)['env'].pop()=={'name':'EIGHTI_SHADOW_MCP','value':'true'}
 assert container(enabled)['ports']==[{'name':'http','containerPort':8080}]
 assert 'EIGHTI_SHADOW_MCP' not in str(m.render(*args))
 m.CUSTOMER['loopbackMCP']=False
 assert (enabled,contract)==m.render(*args,directory=pins)


def test_plugin_needs_directory_and_preserves_existing_host_and_shadow():
 import json
 m=module()
 args=('ghcr.io/8iops/8i-runtime@sha256:'+'a'*64,'b'*40)
 pins=json.loads((ROOT/'operations/catalog-directory/re8ch-bindings.json').read_text())
 assert 'EIGHTI_PLUGIN_MCP' not in str(m.render(*args))
 enabled,contract=m.render(*args,directory=pins)
 env=enabled[1]['spec']['template']['spec']['containers'][0]['env']
 assert env.count({'name':'EIGHTI_PLUGIN_MCP','value':'true'})==1
 env.remove({'name':'EIGHTI_PLUGIN_MCP','value':'true'})
 m.CUSTOMER['pluginMCP']=False
 assert (enabled,contract)==m.render(*args,directory=pins)


def test_public_directory_only_links_the_public_product_repository():
 import json
 m=module()
 objects,_=m.render('ghcr.io/8iops/8i-runtime@sha256:'+'a'*64,'b'*40)
 env=objects[1]['spec']['template']['spec']['containers'][0]['env']
 value,=[e['value'] for e in env if e['name']=='EIGHTI_PUBLIC_DIRECTORY']
 assert json.loads(value)=={'organization':'re8ch','repositories':['8iops/agent-gitops']}


def test_local_nodes_use_only_the_public_identity_endpoints():
 import json
 m=module()
 objects,_=m.render('ghcr.io/8iops/8i-runtime@sha256:'+'a'*64,'b'*40)
 env=objects[1]['spec']['template']['spec']['containers'][0]['env']
 value,=[e['value'] for e in env if e['name']=='EIGHTI_NODE_AUTHORITY']
 assert json.loads(value)=={'endpoint':'https://api.re8ch.com/auth/v2/node','rpc':'https://db-rw.re8ch.com/identity/rest/v1/rpc'}


def test_verified_private_mail_projection():
 import yaml
 from operations.releases import unified_bundle
 m=module()
 args=('ghcr.io/8iops/8i-runtime@sha256:'+'a'*64,'b'*40)
 for bad in ('../shared','0','',-1,'1/secret','0001'):
  with pytest.raises(ValueError):m.render(*args,mail_generation=bad)
 objects,c=m.render(*args,mail_generation='1')
 pod=objects[1]['spec']['template']['spec']
 init,=pod['initContainers']
 main,=pod['containers']
 assert init['image']==main['image']
 assert init['args'][-2:]==['--mail-binding-hash',m.MAIL_BINDING_HASH]
 assert len(m.MAIL_BINDING_HASH)==64
 vols={v['name']:v for v in pod['volumes']}
 assert vols['custody-input']['secret']['secretName']=='eighti-centurion-mail-v1'
 assert [v['key'] for v in vols['custody-input']['secret']['items']]==['credential-files.json','solaris.json','zenith.json']
 assert vols['custody-output']['emptyDir']['medium']=='Memory'
 assert {v['name'] for v in main['volumeMounts']}=={'installation-identity','custody-output'}
 assert all(v['readOnly'] for v in main['volumeMounts'])
 assert not pod['automountServiceAccountToken'] and pod['securityContext']['runAsUser']==65532
 assert not any(v['name']=='installation-identity' for v in init['volumeMounts'])
 assert {i['name']:i.get('value') for i in main['env']}['EIGHTI_STALWART_ORIGIN']=='https://id.re8ch.com'
 archive,meta=unified_bundle.compile_bundle(c,yaml.safe_dump_all(objects).encode())
 assert archive and len(meta['inventory'])==4
