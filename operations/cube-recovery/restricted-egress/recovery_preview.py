"""Offline recovery review only. No Kubernetes client, patch output or authority."""
import argparse
import hashlib
import json
import re
import sys
from copy import deepcopy
from pathlib import Path

HERE = Path(__file__).resolve().parent
IMAGES = json.loads((HERE.parent / 'images.lock.json').read_text())
NEW = json.loads((HERE / 'release.json').read_text())['networkAgent']


def locked(key):
    image = IMAGES[key]
    return f"{image['repository']}:{image['tag']}@{image['digest']}"


OLD = locked('networkAgent')


def digest(data):
    return hashlib.sha256(json.dumps(data, sort_keys=True, separators=(',', ':')).encode()).hexdigest()


def require(condition):
    if not condition:
        raise ValueError('unverified Cube recovery target')


def inspect(pod, desired):
    meta, spec, status = pod['metadata'], pod['spec'], pod['status']
    require(pod['kind'] == 'Pod' and pod['apiVersion'] == 'v1' and meta['namespace'] == 'cube-trial'
            and re.fullmatch('cube-recovery-node-[a-z0-9]{5}', meta['name'])
            and meta['uid'] and meta['resourceVersion'] and not meta.get('deletionTimestamp')
            and status['phase'] == 'Running' and not spec.get('hostNetwork')
            and not spec.get('ephemeralContainers') and not status.get('ephemeralContainerStatuses'))
    owners = [o for o in meta['ownerReferences'] if o.get('controller') is True]
    require(len(owners) == 1 and owners[0]['kind'] == 'DaemonSet'
            and owners[0]['name'] == 'cube-recovery-node' and owners[0]['uid'])
    identities = {}
    for field in (spec['containers'], status['containerStatuses']):
        require(sorted(c['name'] for c in field) == ['cubelet', 'network-agent'])
    for name, expected in [('cubelet', locked('cubelet')), ('network-agent', desired)]:
        container = next(c for c in spec['containers'] if c['name'] == name)
        state = next(c for c in status['containerStatuses'] if c['name'] == name)
        require(container['image'] == expected and state['imageID'] == re.sub(r':[^/:@]+@', '@', expected)
                and state['ready'] is True and 'running' in state['state'] and state['containerID']
                and type(state['restartCount']) is int and state['restartCount'] >= 0)
        identities[name] = digest([state['containerID'], state['restartCount']])
    return dict(target=digest([meta['namespace'], meta['name'], meta['uid'], owners[0]['uid']]),
                version=digest(meta['resourceVersion']), spec=digest(spec), **identities)


def plan(pod, baseline):
    current = inspect(pod, OLD)
    require(current == baseline)
    replacement = deepcopy(pod['spec'])
    next(c for c in replacement['containers'] if c['name'] == 'network-agent')['image'] = NEW
    return dict(before=current, afterSpec=digest(replacement), image=NEW, previewOnly=True)


def rollback(pod, previous, read_drain):
    """Recheck a fresh post-upgrade snapshot and trusted, node-wide native drain."""
    current = inspect(pod, NEW)
    before = previous['before']
    require(previous['image'] == NEW and current['target'] == before['target']
            and current['cubelet'] == before['cubelet'] and current['spec'] == previous['afterSpec']
            and current['network-agent'] != before['network-agent'] and current['version'] != before['version'])
    restored = deepcopy(pod['spec'])
    next(c for c in restored['containers'] if c['name'] == 'network-agent')['image'] = OLD
    require(digest(restored) == before['spec'])
    # An unknown seed history is treated as seeded. A bare timeout is insufficient.
    drain = read_drain()
    require(drain['snapshot'] == current and drain['refreshFenced'] is True
            and type(drain['quietSeconds']) is int and drain['quietSeconds'] >= 120
            and drain['complete'] is True and drain['activeL7Entries'] == []
            and isinstance(drain['taps'], list) and isinstance(drain['inspectedTaps'], list)
            and drain['taps'] and all(isinstance(t, str) and t for t in drain['taps'])
            and len(set(drain['taps'])) == len(drain['taps'])
            and sorted(drain['taps']) == sorted(drain['inspectedTaps']))
    return dict(before=current, afterSpec=digest(restored), image=OLD, previewOnly=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--baseline', type=Path)
    args = parser.parse_args()
    live = json.load(sys.stdin)
    print(json.dumps(plan(live, json.loads(args.baseline.read_text())) if args.baseline else inspect(live, OLD)))
