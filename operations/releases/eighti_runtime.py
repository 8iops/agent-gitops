#!/usr/bin/env python3
"""Materialize one reviewed RE8CH customer installation, never a product publisher.

The output is consumed by the existing signed static-release workflow. No API,
credentials, kubeconfig or runtime writer is invoked here.
"""
import argparse
import base64
import hashlib
import json
from pathlib import Path
import re
import yaml

ROOT = Path(__file__).resolve().parents[2]
RID = 'agent-runtime-exact-eighti-runtime'
NAMESPACE = 'tenant-infrastructure'
NAME = 'eighti-runtime'
CUSTOMER = {
    'issuer': 'https://db-rw.re8ch.com/auth/v1',
    'audience': 'authenticated',
    # This canonical RPC reconciles personal organization/active context; POST requires the writable authority.
    'resolver': 'https://db-rw.re8ch.com/identity/rest/v1/rpc/my_tenant_runtime_contexts',
    'databaseSecret': 'mcp-catalog-database',
    'databaseKey': 'MCP_CATALOG_DATABASE_URL',
    'loopbackMCP': True,
    'pluginMCP': True,
    'hostname': 'eighti.service.re8ch.com',
    'publicClientID': 'ab15c48b-5a2a-45da-8c4d-793ea9c64939',
    'gatewayName': 're8ch-gateway-canary',
    'gatewayNamespace': 'kube-system',
    'gatewaySection': 'service-wildcard-https',
    'installationAuthority': {
        'endpoint': 'https://auth-origin.re8ch.com/internal/v1/installation/identity',
        'issuer': 'https://kubernetes.default.svc.cluster.local',
        'organization': 're8ch',
        'installation': NAME,
    },
    # Published without sign-in: agent roles, availability and links to these repositories only.
    'publicDirectory': {'organization': 're8ch', 'repositories': ['8iops/agent-gitops']},
    # Identity issues and checks the token of a person's own computer. Needs migration 010.
    'nodeAuthority': {'endpoint': 'https://api.re8ch.com/auth/v2/node', 'rpc': 'https://db-rw.re8ch.com/identity/rest/v1/rpc'},
}

def directory_authority(pins):
    if not isinstance(pins, dict) or set(pins) - {'Consumers'} != {'Binding', 'CatalogBinding', 'JWKS'}:
        raise ValueError('expected two binding references and public JWKS')
    refs = [pins[k] for k in ('Binding', 'CatalogBinding')]
    if not all(isinstance(r, str) and re.fullmatch('toolbind_[a-f0-9]{32}', r) for r in refs) or refs[0] == refs[1]:
        raise ValueError('distinct tool bindings required')
    if 'Consumers' in pins:
        consumers = pins['Consumers']
        if not isinstance(consumers, list) or len(consumers) != 1:
            raise ValueError('expected only the reviewed Re8ch consumer')
        buyer = consumers[0]
        if (not isinstance(buyer, dict) or set(buyer) != {'Tenant', 'Binding', 'CatalogBinding'}
                or buyer['Tenant'] != 're8ch'):
            raise ValueError('expected both Re8ch read bindings')
        buyer_refs = [buyer[k] for k in ('Binding', 'CatalogBinding')]
        if (not all(isinstance(r, str) and re.fullmatch('toolbind_[a-f0-9]{32}', r) for r in buyer_refs)
                or len(set(refs + buyer_refs)) != 4):
            raise ValueError('consumer bindings must be distinct from provider and each other')
    jwks = pins['JWKS']
    if not isinstance(jwks, dict) or set(jwks) != {'keys'} or not isinstance(jwks['keys'], list) or not jwks['keys']:
        raise ValueError('missing public signing keys')
    seen = set()
    for key in jwks['keys']:
        if not isinstance(key, dict) or set(key) != {'kty','kid','alg','use','n','e'} or not all(isinstance(v,str) for v in key.values()):
            raise ValueError('only public signing key fields allowed')
        if (key['kty'],key['alg'],key['use'],key['e']) != ('RSA','RS256','sig','AQAB') or not key['kid'] or key['kid'] in seen:
            raise ValueError('invalid signing key metadata')
        seen.add(key['kid'])
        n = key['n']
        if not re.fullmatch('[A-Za-z0-9_-]+', n) or int.from_bytes(base64.urlsafe_b64decode(n+'=='), 'big').bit_length() < 2048:
            raise ValueError('invalid public key')
    return dict(pins, Issuer='https://tools.service.re8ch.com/invocation',
                Audience='https://'+CUSTOMER['hostname'], Tenant='8iops', Owner='8iops')


def render(image, revision, directory=None):
    if not re.fullmatch(r'ghcr\.io/8iops/8i-runtime@sha256:[a-f0-9]{64}', image) or image.endswith('0'*64):
        raise ValueError('independent immutable 8i runtime image required')
    if not re.fullmatch(r'[a-f0-9]{40}', revision) or revision == '0'*40:
        raise ValueError('reviewed producer source revision required')
    meta = lambda: {'name': NAME, 'namespace': NAMESPACE}
    labels = {'app.kubernetes.io/name': NAME, 'app.kubernetes.io/part-of': '8i'}
    env = [{'name':'EIGHTI_DATABASE_URL','valueFrom':{'secretKeyRef':{'name':CUSTOMER['databaseSecret'],'key':CUSTOMER['databaseKey']}}}]
    env += [{'name':name,'value':value} for name,value in [('EIGHTI_LISTEN',':8080'),('EIGHTI_OIDC_ISSUER',CUSTOMER['issuer']),('EIGHTI_OIDC_AUDIENCE',CUSTOMER['audience']),('EIGHTI_ORGANIZATION_RESOLVER',CUSTOMER['resolver']),
        ('EIGHTI_USERHUB_CLIENT_ID',CUSTOMER['publicClientID']),('EIGHTI_PUBLIC_ORIGIN','https://'+CUSTOMER['hostname'])]]
    authority = CUSTOMER['installationAuthority']
    env.append({'name':'EIGHTI_INSTALLATION_AUTHORITY','value':json.dumps(authority, separators=(',',':'))})
    env.append({'name':'EIGHTI_PUBLIC_DIRECTORY','value':json.dumps(CUSTOMER['publicDirectory'], separators=(',',':'))})
    env.append({'name':'EIGHTI_NODE_AUTHORITY','value':json.dumps(CUSTOMER['nodeAuthority'], separators=(',',':'))})
    # Identity controls this non-credential map. Project only the designated
    # key as a directory so a later issuance or revocation reaches live Pods.
    bindings_dir = '/var/run/eighti/catalog'
    key = 'upstream-bindings.json'
    env.append({'name':'EIGHTI_UPSTREAM_BINDINGS_FILE','value':bindings_dir+'/'+key})
    if directory is not None:
        env.append({'name':'EIGHTI_INSTALLED_CATALOG','value':'/var/run/eighti/publications/installed.json'})
        env.append({'name':'EIGHTI_DIRECTORY_AUTHORITY','value':json.dumps(directory_authority(directory), sort_keys=True, separators=(',',':'))})
        if CUSTOMER.get('pluginMCP') is True:
            env.append({'name':'EIGHTI_PLUGIN_MCP','value':'true'})
        if CUSTOMER.get('loopbackMCP') is True:
            env.append({'name':'EIGHTI_SHADOW_MCP','value':'true'})
    objects = [
      {'apiVersion':'v1','kind':'ServiceAccount','metadata':meta(),'automountServiceAccountToken':False},
      {'apiVersion':'apps/v1','kind':'Deployment','metadata':meta(),'spec':{'replicas':1,'progressDeadlineSeconds':180,'selector':{'matchLabels':labels},'template':{'metadata':{'labels':labels,'annotations':{'products.8iops.com/source-revision':revision,'products.8iops.com/hive-schema':'011'}},'spec':{'nodeSelector':{'kubernetes.io/arch':'amd64'},'serviceAccountName':NAME,'automountServiceAccountToken':False,'securityContext':{'runAsNonRoot':True,'runAsUser':65532,'runAsGroup':65532,'seccompProfile':{'type':'RuntimeDefault'}},'containers':[{'name':'runtime','image':image,'ports':[{'name':'http','containerPort':8080}],'env':env,'readinessProbe':{'httpGet':{'path':'/readyz','port':'http'},'periodSeconds':5,'timeoutSeconds':3},'livenessProbe':{'httpGet':{'path':'/livez','port':'http'},'periodSeconds':15,'timeoutSeconds':3},'resources':{'requests':{'cpu':'25m','memory':'64Mi'},'limits':{'cpu':'500m','memory':'256Mi'}},'securityContext':{'allowPrivilegeEscalation':False,'readOnlyRootFilesystem':True,'capabilities':{'drop':['ALL']}}}]}}}},
      {'apiVersion':'v1','kind':'Service','metadata':meta(),'spec':{'type':'ClusterIP','selector':labels,'ports':[{'name':'http','port':8080,'targetPort':'http'}]}},
      {'apiVersion':'gateway.networking.k8s.io/v1','kind':'HTTPRoute','metadata':{**meta(),'labels':{'public.re8ch.com/external-dns':'enabled'},'annotations':{'external-dns.alpha.kubernetes.io/hostname':CUSTOMER['hostname'],'external-dns.alpha.kubernetes.io/cloudflare-proxied':'false','external-dns.alpha.kubernetes.io/ttl':'60'}},'spec':{'hostnames':[CUSTOMER['hostname']],'parentRefs':[{'name':CUSTOMER['gatewayName'],'namespace':CUSTOMER['gatewayNamespace'],'sectionName':CUSTOMER['gatewaySection']}],'rules':[{'matches':[{'path':{'type':'PathPrefix','value':'/'}}],'backendRefs':[{'name':NAME,'port':8080}]}]}},
    ]
    pod = objects[1]['spec']['template']['spec']
    audience = 'urn:biziops:installation:identity:' + authority['organization'] + ':' + authority['installation']
    pod['volumes'] = [{'name':'installation-identity','projected':{'defaultMode':0o400,'sources':[
        {'serviceAccountToken':{'audience':audience,'expirationSeconds':3600,'path':'token'}}]}}]
    pod['containers'][0]['volumeMounts'] = [
        {'name':'installation-identity','mountPath':'/var/run/eighti/identity','readOnly':True}]
    pod['volumes'].append({'name':'catalog-bindings','secret':{
        'secretName':'eighti-catalog-issued-invocations','optional':True,
        'defaultMode':0o444,'items':[{'key':key,'path':key}]}})
    pod['containers'][0]['volumeMounts'].append({
        'name':'catalog-bindings','mountPath':bindings_dir,'readOnly':True})
    if directory is not None:
        # Metadata is projected independently from identity. Never mount a token
        # or subPath here. ConfigMap changes become visible without a rollout.
        pod['volumes'].append({'name':'catalog-publications','configMap':{
            'name':'eighti-installed-catalog','optional':True,'defaultMode':0o444,
            'items':[{'key':'installed.json','path':'installed.json'}]}})
        pod['containers'][0]['volumeMounts'].append({
            'name':'catalog-publications','mountPath':'/var/run/eighti/publications','readOnly':True})
    c=yaml.safe_load((ROOT/'contracts/agent-runtime-exact-tenant-control-controller.yaml').read_text())
    c['metadata']['name']=RID;s=c['spec'];s['source']['path']='releases/'+RID
    s['authorization']={'fieldManager':'re8ch-release/'+RID,'resources':['apps/Deployment','core/Service','core/ServiceAccount','gateway.networking.k8s.io/HTTPRoute'],'objectNames':[NAME],'allowClusterScoped':False,'requireExisting':False}
    identities=sorted(f"{'core' if '/' not in x['apiVersion'] else x['apiVersion'].split('/')[0]}/{x['kind']}/{NAMESPACE}/{NAME}" for x in objects)
    s['inventory']['digest']='sha256:'+hashlib.sha256((json.dumps(identities,separators=(',',':'))+'\n').encode()).hexdigest()
    s['lifecycle']={'prune':True,'healthTimeoutSeconds':180,'protectedKinds':['Namespace','Secret','PersistentVolumeClaim'],'deletionAllowlist':identities}
    return objects,c

def main():
    p=argparse.ArgumentParser();p.add_argument('--image',required=True);p.add_argument('--source-revision',required=True);a=p.parse_args()
    pins=ROOT/'operations/catalog-directory/re8ch-bindings.json'
    objects,c=render(a.image,a.source_revision,json.loads(pins.read_text()) if pins.exists() else None)
    folder=ROOT/'releases'/RID;folder.mkdir(parents=True,exist_ok=True)
    (folder/'resources.yaml').write_text(yaml.safe_dump_all(objects,sort_keys=False))
    (folder/'kustomization.yaml').write_text('apiVersion: kustomize.config.k8s.io/v1beta1\nkind: Kustomization\nresources:\n- resources.yaml\n')
    (ROOT/'contracts'/f'{RID}.yaml').write_text(yaml.safe_dump(c,sort_keys=False))

if __name__=='__main__':main()
