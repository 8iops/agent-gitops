"""Render two private tenant backends. The Catalog entries own their own lifecycle."""
import base64
import hashlib
import json
from pathlib import Path
import re
import sys
import uuid
import yaml

NS = 're8ch-default'
OIDC = 'https://db-rw.re8ch.com'
ROOT = Path(__file__).resolve().parents[2]


def render(subject, public_key, image, stagehand):
    if not uuid.UUID(subject).int or str(uuid.UUID(subject)) != subject:
        raise ValueError('missing PG Identity subject')
    key = base64.b64decode(public_key, validate=True)
    if len(key) != 65 or key[0] != 4:
        raise ValueError('invalid operator public key')
    if not re.fullmatch(r'ghcr\.io/8iops/merchant-mcp@sha256:[a-f0-9]{64}', image):
        raise ValueError('expected immutable merchant provider')
    if not re.fullmatch(r'ghcr\.io/8iops/merchant-stagehand@sha256:[a-f0-9]{64}', stagehand):
        raise ValueError('expected immutable Stagehand runtime')
    # Reuse reviewed browser settings, never the admin workspace spec or bindings.
    template = ROOT/'releases/agent-runtime-exact-merchant-pair/resources.yaml'
    for slot, doc in zip(('a','b'), yaml.safe_load_all(template.read_text()), strict=True):
        name = 'merchant-'+slot
        if doc['metadata']['name'] != name:
            raise ValueError('unexpected account')
        doc['metadata'] = {'name': name, 'namespace': NS}
        pod = doc['spec']['template']['spec']
        pod.pop('imagePullSecrets', None)
        steel, console = pod['containers']
        console['image'] = stagehand
        console['env'] = [{'name': k, 'value': v} for k,v in {
            'WORKSPACE': slot.upper(), 'LOCAL_PORT': '18761' if slot=='a' else '18762',
            'OPERATOR_PUBLIC_KEY': public_key, 'OPEN_MERCHANT':'yes'}.items()]
        console['securityContext']['runAsGroup'] = 65532
        mount = {'name':'dispatch', 'mountPath':'/run/merchant'}
        console['volumeMounts'].append(mount)
        pod['volumes'] = [
            {'name':'profile','persistentVolumeClaim':{'claimName':name}},
            {'name':'shm','emptyDir':{'medium':'Memory','sizeLimit':'1Gi'}},
            {'name':'ui','configMap':{'name':'merchant-console-v5'}},
            {'name':'dispatch','emptyDir':{'medium':'Memory','sizeLimit':'1Mi'}},
            {'name':'tls','secret':{'secretName':'merchant-mcp-'+slot+'-tls'}}]
        env = {'WORKSPACE':slot.upper(), 'MERCHANT_SUBJECT':subject,
               'MERCHANT_TENANT':'re8ch',
               'MERCHANT_ORIGIN':'https://re8ch-catalog-'+hashlib.sha256(('re8ch/merchant/'+name).encode()).hexdigest()[:24]+'.apps.re8ch.com',
               'MERCHANT_OIDC_ISSUER':OIDC+'/auth/v1',
               'MERCHANT_OIDC_AUDIENCE':'authenticated',
               'MERCHANT_ORGANIZATION_RESOLVER':OIDC+'/identity/rest/v1/rpc/my_tenant_runtime_contexts',
               'TLS_CERT_FILE':'/run/tls/tls.crt','TLS_KEY_FILE':'/run/tls/tls.key'}
        pod['containers'].append({
            'name':'merchant-mcp','image':image,
            'env':[{'name':k,'value':v} for k,v in env.items()],
            'volumeMounts':[dict(mount,readOnly=True),{'name':'tls','mountPath':'/run/tls','readOnly':True}],
            'securityContext':{'allowPrivilegeEscalation':False,'readOnlyRootFilesystem':True,
                               'runAsNonRoot':True,'runAsUser':65532,'runAsGroup':65532,
                               'capabilities':{'drop':['ALL']},'seccompProfile':{'type':'RuntimeDefault'}},
            'readinessProbe':{'httpGet':{'scheme':'HTTPS','path':'/livez','port':8787},'timeoutSeconds':3},
            'resources':{'requests':{'cpu':'20m','memory':'32Mi'},'limits':{'cpu':'250m','memory':'256Mi'}}})
        yield doc


if __name__ == '__main__':
    print(json.dumps(list(render(**json.load(sys.stdin)))))
