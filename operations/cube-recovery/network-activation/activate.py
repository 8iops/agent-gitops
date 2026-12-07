"""Single-use, exact existing-Pod network-agent image activation."""
import hashlib
import json
import ssl
import time
import urllib.request
from pathlib import Path

if not __debug__:
    raise RuntimeError('optimized Python is forbidden for the guarded activation')

NAMESPACE = 'cube-trial'
POD = 'cube-recovery-node-27fls'
STATE = 'agent-runtime-cube-network-activation-state'
OLD = 'ghcr.io/woomou/cubesandbox-network-agent@sha256:9d73285e757cd92d04803914e36b65acce1e207c43532e18ed9bd7253207e3e4'
NEW = 'ghcr.io/8iops/cubesandbox-network-agent@sha256:1a166319659aaa414116438de284d23f4a4ee00df52e06ff8e98b3eac03bd7fe'


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'))


def spec_digest(value):
    return hashlib.sha256((json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=False) + '\n').encode()).hexdigest()


class API:
    def __init__(self):
        root = Path('/var/run/secrets/kubernetes.io/serviceaccount')
        self.token = (root / 'token').read_text().strip()
        class NoRedirect(urllib.request.HTTPRedirectHandler):
            def redirect_request(self, *args, **kwargs):
                raise ValueError('fixed Kubernetes API redirects forbidden')
        self.opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect(), urllib.request.HTTPSHandler(context=ssl.create_default_context(cafile=str(root / 'ca.crt'))))

    def call(self, kind, name, patch=None, dry=False):
        assert (kind, name) in {('pods', POD), ('configmaps', STATE)}
        path = f'/api/v1/namespaces/{NAMESPACE}/{kind}/{name}'
        if dry:
            assert kind == 'pods' and patch is not None
            path += '?dryRun=All'
        request = urllib.request.Request('https://kubernetes.default.svc' + path,
            data=canonical(patch).encode() if patch is not None else None,
            headers={'Authorization': 'Bearer ' + self.token, 'Content-Type': 'application/json-patch+json'},
            method='PATCH' if patch is not None else 'GET')
        # urllib performs no retry on a lost response. A mutating unknown is
        # inspected by the next invocation, never dispatched for a second time.
        with self.opener.open(request, timeout=15) as response:
            return json.load(response)


def inspect(pod, baseline):
    meta, spec = pod['metadata'], pod['spec']
    assert meta['namespace'] == NAMESPACE and meta['name'] == POD
    assert not meta.get('deletionTimestamp'), 'terminating Pod cannot be activated'
    assert meta['uid'] == baseline['podUID'] and not spec.get('hostNetwork', False)
    owners = meta['ownerReferences']
    oi, owner = next((i, x) for i, x in enumerate(owners) if x.get('controller'))
    assert (owner['kind'], owner['name'], owner['uid']) == ('DaemonSet', 'cube-recovery-node', baseline['ownerUID'])
    statuses = pod['status']['containerStatuses']
    ci, cubelet = next((i, x) for i, x in enumerate(statuses) if x['name'] == 'cubelet')
    assert cubelet['containerID'] == baseline['cubeletID'] and cubelet['restartCount'] == baseline['cubeletRestarts'] and cubelet['ready']
    containers = spec['containers']
    assert next(x['image'] for x in containers if x['name'] == 'cubelet') == baseline['cubeletImage']
    ni, network = next((i, x) for i, x in enumerate(containers) if x['name'] == 'network-agent')
    assert network['image'] in {OLD, NEW}
    return oi, ci, ni


def plan(pod, baseline):
    oi, ci, ni = inspect(pod, baseline)
    assert spec_digest(pod['spec']) == baseline['podSpecSHA256']
    network = next(x for x in pod['status']['containerStatuses'] if x['name'] == 'network-agent')
    assert network['containerID'] == baseline['networkContainerID'] and network['imageID'] == OLD
    assert pod['spec']['containers'][ni]['image'] == OLD
    pairs = [('/metadata/uid', baseline['podUID']), ('/metadata/resourceVersion', pod['metadata']['resourceVersion']),
        (f'/metadata/ownerReferences/{oi}/uid', baseline['ownerUID']),
        (f'/metadata/ownerReferences/{oi}/kind', 'DaemonSet'), (f'/metadata/ownerReferences/{oi}/name', 'cube-recovery-node'),
        (f'/status/containerStatuses/{ci}/containerID', baseline['cubeletID']),
        (f'/status/containerStatuses/{ci}/restartCount', baseline['cubeletRestarts']),
        (f'/spec/containers/{ni}/name', 'network-agent'), (f'/spec/containers/{ni}/image', OLD)]
    return [{'op': 'test', 'path': key, 'value': value} for key, value in pairs] + [{'op': 'replace', 'path': f'/spec/containers/{ni}/image', 'value': NEW}]


def transition(api, state, phase, extra=None):
    data = {**state['data'], **(extra or {}), 'phase': phase}
    patch = [{'op': 'test', 'path': '/metadata/resourceVersion', 'value': state['metadata']['resourceVersion']},
        {'op': 'test', 'path': '/data', 'value': state['data']}, {'op': 'replace', 'path': '/data', 'value': data}]
    result = api.call('configmaps', STATE, patch)
    assert result['data'] == data
    return result


def observe(api, baseline, spec_sha):
    deadline = time.monotonic() + 100
    while True:
        pod = api.call('pods', POD)
        _, _, ni = inspect(pod, baseline)
        if pod['spec']['containers'][ni]['image'] == OLD:
            assert spec_digest(pod['spec']) == baseline['podSpecSHA256']
            assert time.monotonic() < deadline, 'unknown application: old image remains; never redispatch'
            time.sleep(2)
            continue
        assert spec_digest(pod['spec']) == spec_sha
        network = next(x for x in pod['status']['containerStatuses'] if x['name'] == 'network-agent')
        if (network.get('ready') and network.get('containerID') and network['containerID'] != baseline['networkContainerID']
                and network.get('imageID') == NEW and 'running' in network.get('state', {})):
            return
        assert time.monotonic() < deadline, 'new network-agent health remains unverified'
        time.sleep(2)


def run(api):
    state = api.call('configmaps', STATE)
    baseline = json.loads(state['data']['baseline'])
    assert set(baseline) == {'podUID', 'ownerUID', 'cubeletID', 'cubeletRestarts', 'cubeletImage', 'podSpecSHA256', 'networkContainerID'}
    assert all(baseline[x] for x in baseline if x != 'cubeletRestarts') and type(baseline['cubeletRestarts']) is int and baseline['cubeletRestarts'] >= 0
    phase = state['data']['phase']
    assert phase in {'pending', 'intent', 'applying', 'completed'}
    if phase != 'pending':
        assert state['data']['targetImage'] == NEW
        observe(api, baseline, state['data']['specSHA256'])
        if phase != 'completed':
            transition(api, state, 'completed')
        return
    before = api.call('pods', POD)
    patch = plan(before, baseline)
    preview = api.call('pods', POD, patch, dry=True)
    inspect(preview, baseline)
    expected = json.loads(canonical(before['spec']))
    expected['containers'][inspect(before, baseline)[2]]['image'] = NEW
    assert preview['spec'] == expected, 'dry-run changed fields outside network-agent image'
    state = transition(api, state, 'intent', {'targetImage': NEW, 'patch': canonical(patch),
        'patchSHA256': hashlib.sha256(canonical(patch).encode()).hexdigest(),
        'specSHA256': spec_digest(expected)})
    state = transition(api, state, 'applying')
    try:
        applied = api.call('pods', POD, patch)
    except Exception:
        # Even with Job retries disabled, a lost response gets one bounded
        # read-only reconciliation here. Never issue a second Pod patch.
        observe(api, baseline, state['data']['specSHA256'])
    else:
        assert applied['spec'] == expected
    observe(api, baseline, state['data']['specSHA256'])
    transition(api, state, 'completed')


if __name__ == '__main__':
    run(API())
    print('exact network-agent image ready; Pod and Cubelet identities preserved')
