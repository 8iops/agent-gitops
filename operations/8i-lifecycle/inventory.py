"""Derive reviewed Stalwart lifecycle sets without expanding data deletion rights."""
import argparse
import hashlib
import json
from pathlib import Path
import yaml

ROOT = Path(__file__).resolve().parents[2]
RETAIN = {'PersistentVolumeClaim','PersistentVolume','Secret','Namespace','CustomResourceDefinition'}
# Retained configuration/certificates keep recovery and customer credentials intact.
STOP = {'Deployment','StatefulSet','CronJob','Service','HTTPRoute','TCPRoute','Ingress'}

def inventory():
    path = ROOT/'releases/agent-runtime-domain-mail-system/resources.yaml'
    values = [v for v in yaml.safe_load_all(path.read_text()) if v]
    objects=[]
    for value in values:
        kind=value['kind'];meta=value['metadata']
        if meta.get('namespace') != 'mail-system':
            raise ValueError('unexpected component namespace')
        group=value['apiVersion'].split('/')[0] if '/' in value['apiVersion'] else 'core'
        ident='/'.join([group,kind,meta['namespace'],meta['name']])
        objects.append({'identity':ident,'revokeAction':'stop' if kind in STOP else 'retain','dataProtected':kind in RETAIN})
    objects.sort(key=lambda x:x['identity'])
    encoded=json.dumps(objects,sort_keys=True,separators=(',',':')).encode()
    return {'product':'8i','component':'stalwart','sourceSHA256':hashlib.sha256(path.read_bytes()).hexdigest(),
            'inventorySHA256':hashlib.sha256(encoded).hexdigest(),'objects':objects,
            'execution':'requires reviewed UID-bound controller plan; this inventory grants no authority',
            'retainCustomerData':True}

if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.parse_args()
    print(json.dumps(inventory(),indent=2))
