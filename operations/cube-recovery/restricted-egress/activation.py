"""Render guarded, non-secret Kubernetes patches; never contacts a cluster."""
import argparse
import ipaddress
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
LOCK = json.loads((HERE / 'release.json').read_text())

def render(snapshot, stage):
    meta = snapshot['metadata']
    if meta['namespace'] != 'cube-trial' or not meta['name'].startswith('cube-recovery-node-'):
        raise ValueError('exact existing Cube recovery Pod required')
    if not meta.get('uid') or not meta.get('resourceVersion') or snapshot.get('hostNetwork'):
        raise ValueError('UID/resourceVersion and isolated Pod netns required')
    network=ipaddress.ip_network(snapshot['networkCIDR'],strict=True)
    if network.version!=4 or not network.is_private or str(network.network_address+1)!=snapshot['gateway']:
        raise ValueError('gateway must match observed private sandbox CIDR')
    owner=snapshot['controller'];cubelet=snapshot['cubelet']
    if owner['kind']!='DaemonSet' or owner['name']!='cube-recovery-node' or not owner['uid'] or not cubelet['containerID']:
        raise ValueError('exact owning DaemonSet and existing Cubelet required')
    guard = [{'op':'test','path':'/metadata/uid','value':meta['uid']}, {'op':'test','path':'/metadata/resourceVersion','value':meta['resourceVersion']}]
    guard.extend([{'op':'test','path':f"/metadata/ownerReferences/{owner['index']}/uid",'value':owner['uid']},
        {'op':'test','path':f"/metadata/ownerReferences/{owner['index']}/name",'value':'cube-recovery-node'},
        {'op':'test','path':f"/status/containerStatuses/{cubelet['index']}/containerID",'value':cubelet['containerID']},
        {'op':'test','path':f"/status/containerStatuses/{cubelet['index']}/restartCount",'value':cubelet['restartCount']}])
    if stage == 'network':
        containers = snapshot['containers']
        index = next(i for i,c in enumerate(containers) if c['name']=='network-agent')
        if not any(c['name']=='cubelet' for c in containers): raise ValueError('Cubelet identity missing')
        old = containers[index]['image']
        if old not in (LOCK['previousNetworkAgent'], LOCK['networkAgent']): raise ValueError('unreviewed current network-agent image')
        return guard + [{'op':'test','path':f'/spec/containers/{index}/name','value':'network-agent'}, {'op':'test','path':f'/spec/containers/{index}/image','value':old}, {'op':'replace','path':f'/spec/containers/{index}/image','value':LOCK['networkAgent']}]
    if stage not in ('proxy','net'): raise ValueError('unknown stage')
    name = 'restricted-egress-' + stage + '-d2167f9'
    if name in snapshot.get('ephemeralContainerNames', []): raise ValueError('already allocated: read back existing container; never append a duplicate')
    config = {'name':name,'image':LOCK['cubeEgress' if stage=='proxy' else 'cubeEgressNet'], 'imagePullPolicy':'IfNotPresent','stdin':False,'tty':False,'securityContext':{'runAsUser':0,'privileged':False,'capabilities':{'drop':['ALL'],'add':(['NET_ADMIN','NET_RAW','NET_BIND_SERVICE','CHOWN','SETUID','SETGID','DAC_READ_SEARCH'] if stage=='proxy' else ['NET_ADMIN','NET_RAW','SYS_MODULE'])}}}
    if stage=='proxy':
        config['command']=['/bin/bash','-ec',(HERE/'proxy-start.sh').read_text()]
        config['env']=[{'name':'CUBE_SANDBOX_NETWORK_CIDR','value':snapshot['networkCIDR']},{'name':'CUBE_EGRESS_BOOTSTRAP_URL','value':'http://127.0.0.1:19090/v1/policies/dump'},{'name':'CUBE_EGRESS_DEBUG_DUMP','value':'0'}]
    else:
        network=ipaddress.ip_network(snapshot['networkCIDR'],strict=True)
        if network.version!=4 or not network.is_private or str(network.network_address+1)!=snapshot['gateway']:
            raise ValueError('gateway must match observed private sandbox CIDR')
        config['env']=[{'name':'CUBE_INGRESS_IFACE','value':'cube-dev'},{'name':'CUBE_SANDBOX_NETWORK_CIDR','value':snapshot['networkCIDR']},{'name':'CUBE_EGRESS_NET_INITIAL_WAIT_SECONDS','value':'30'},{'name':'CUBE_EGRESS_NET_REAPPLY_INTERVAL_SECONDS','value':'30'}]
    if not snapshot.get('ephemeralContainersFieldPresent'):
        guard.append({'op':'add','path':'/spec/ephemeralContainers','value':[]})
    return guard + [{'op':'add','path':'/spec/ephemeralContainers/-','value':config}]

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--snapshot',type=Path,required=True);p.add_argument('--stage',choices=['network','proxy','net'],required=True)
    args=p.parse_args();print(json.dumps(render(json.loads(args.snapshot.read_text()),args.stage),indent=2))
