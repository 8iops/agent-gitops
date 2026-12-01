"""Inside the bounded executor only: emit selected metadata, never env/Secret data."""
import argparse
import json
import sys

def extract(pod,cidr,gateway):
    meta=pod['metadata'];spec=pod['spec'];statuses=pod['status']['containerStatuses']
    owners=meta['ownerReferences']
    oi,owner=next((i,o) for i,o in enumerate(owners) if o.get('controller'))
    si,cs=next((i,s) for i,s in enumerate(statuses) if s['name']=='cubelet')
    return {'metadata':{k:meta[k] for k in ['name','namespace','uid','resourceVersion']},'hostNetwork':spec.get('hostNetwork',False),
        'controller':{**{k:owner[k] for k in ['kind','name','uid']},'index':oi},
        'cubelet':{**{k:cs[k] for k in ['containerID','restartCount']},'index':si},
        'containers':[{k:c[k] for k in ['name','image']} for c in spec['containers']],
        'ephemeralContainersFieldPresent':'ephemeralContainers' in spec,
        'ephemeralContainerNames':[c['name'] for c in spec.get('ephemeralContainers',[])],
        'networkCIDR':cidr,'gateway':gateway}

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--network-cidr',required=True);p.add_argument('--gateway',required=True);a=p.parse_args()
    print(json.dumps(extract(json.load(sys.stdin),a.network_cidr,a.gateway),indent=2))
