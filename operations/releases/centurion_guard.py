"""R640 only. Warm before projecting credentials; restore one failed image promotion."""
import argparse
import copy
import json
import os
from pathlib import Path
import re

import yaml

from operation_materialize import accepted_bundle, hydrate, request, state_configmap_name, state_patch
from ssa_executor import Executor, Rejected, load_archive
from unified_bundle import canonical, digest
from writer_fence import optional_hold

RELEASE = 'agent-runtime-exact-centurion'
NS = 're8ch-centurion'
CACHE = 'centurion-image-cache'
REFERENCE = 'oci://ghcr.io/8iops/agent-gitops-release/' + RELEASE
CONTRACT = Path('contracts') / (RELEASE + '.yaml')
RUNTIME = r'ghcr.io/8iops/agent-town-runtime@sha256:[0-9a-f]{64}'


def require(value, reason='unexpected Centurion release binding'):
    if not value:
        raise Rejected(reason)


def read(ex, kind, name):
    obj = json.loads(ex.kube_get(['kubectl', 'get', kind, name, '-n', NS, '-o', 'json']).stdout)
    meta = obj['metadata']
    require(obj['kind'] == kind and meta['name'] == name and meta['namespace'] == NS and
            meta.get('uid') and meta.get('resourceVersion') and not meta.get('deletionTimestamp'))
    return obj


def ready(obj):
    status = obj.get('status', {})
    return (obj['spec']['replicas'] == 1 and status.get('observedGeneration') == obj['metadata']['generation']
            and all(status.get(k) == 1 for k in ('replicas', 'updatedReplicas', 'readyReplicas', 'availableReplicas'))
            and not status.get('unavailableReplicas'))


def cache_image(obj):
    pod = obj['spec']['template']['spec']
    container, = pod['containers']
    require(obj['spec']['replicas'] == 1 and pod.get('nodeSelector') == {'kubernetes.io/hostname': 'r640'}
            and pod.get('automountServiceAccountToken') is False
            and not any(pod.get(k) for k in ('initContainers', 'volumes', 'hostNetwork', 'hostPID', 'hostIPC'))
            and container['name'] == 'cache' and not any(container.get(k) for k in ('env', 'envFrom', 'volumeMounts', 'args'))
            and container['command'] == ['python3', '-I', '-c', 'import time;time.sleep(2147483647)']
            and re.fullmatch(RUNTIME, container['image']), 'unexpected cache deployment')
    return container['image']


def warm(ex, image):
    require(re.fullmatch(RUNTIME, image))
    obj = read(ex, 'Deployment', CACHE)
    meta = obj['metadata']
    if cache_image(obj) != image:
        # Only the image field is transferred from the platform bootstrap manager.
        patch = dict(apiVersion='apps/v1', kind='Deployment',
                     metadata={k: meta[k] for k in ('name', 'namespace', 'uid', 'resourceVersion')},
                     spec={'template': {'spec': {'containers': [{'name': 'cache', 'image': image}]}}})
        expected = copy.deepcopy(obj['spec'])
        expected['template']['spec']['containers'][0]['image'] = image
        argv = ['kubectl', 'apply', '--server-side', '--field-manager=re8ch-release/centurion-image-cache',
                '--force-conflicts', '-f', '-', '-o', 'json']
        def apply(dry):
            res = json.loads(ex.command(argv + (['--dry-run=server'] if dry else []), json.dumps(patch)).stdout)
            require(res['metadata']['uid'] == meta['uid'] and res['spec'] == expected,
                    'cache SSA would change more than the selected image')
        apply(True)
        with optional_hold(ex.command):
            apply(False)
    # Waiting on a cold pull must not monopolize the shared cluster lease.
    require(ex.wait_healthy([obj], 2700)[0], 'image cache failed to become ready; existing workers retained')
    live = read(ex, 'Deployment', CACHE)
    require(live['metadata']['uid'] == meta['uid'] and cache_image(live) == image and ready(live),
            'cache did not converge to requested digest')


def image_of(item):
    spec = item['spec']['template']['spec']
    images = {c['image'] for c in spec['containers'] + spec.get('initContainers', [])}
    require(item['kind'] == 'StatefulSet' and item['metadata']['namespace'] == NS and
            spec['nodeSelector'] == {'kubernetes.io/hostname': 'r640'} and len(images) == 1)
    image = images.pop()
    require(re.fullmatch(RUNTIME, image))
    return image


SIGNER = 'GITHUB_AGENT_SIGNING_PEM'


def signer_entries(item):
    pod = item['spec']['template']['spec']
    return [(c, entry) for c in pod['containers'] + pod.get('initContainers', [])
            for entry in c.get('env', []) if entry['name'] == SIGNER]


def normalized(item, added_signer=False):
    image = image_of(item)
    result = copy.deepcopy(item)
    if added_signer:
        entries = signer_entries(result)
        require(len(entries) == 1)
        container, entry = entries[0]
        require(container['name'] == 'userhub-tools' and
                any(container is c for c in result['spec']['template']['spec']['containers']) and
                entry == dict(name=SIGNER, valueFrom=dict(secretKeyRef=dict(
                    name=item['metadata']['name'] + '-login', key=SIGNER))))
        container['env'].remove(entry)
    pod = result['spec']['template']['spec']
    for container in pod['containers'] + pod.get('initContainers', []):
        container['image'] = '<runtime>'
        for entry in container.get('env', []):
            if entry['name'] == 'CENTURION_IMAGE_DIGEST':
                require(entry['value'] == image.split('@')[1])
                entry['value'] = '<digest>'
    return result


def pull(ex, contract, destination, reference, sha):
    require(reference == REFERENCE and re.fullmatch('sha256:[0-9a-f]{64}', sha))
    provenance = contract['spec']['provenance']
    ex.verify_signature({'bundle': dict(reference=reference, digest=sha, signer=provenance['signer'],
                                        issuer=provenance['issuer'])})
    destination.mkdir()
    ex.command(['gitops', 'artifact', 'pull', reference + '@' + sha, '--output', str(destination)], timeout=120)
    return destination / 'release.bundle'


def prepare(root, contract, ex):
    bundle = pull(ex, contract, root / 'candidate', os.environ['OCI_REFERENCE'], os.environ['OCI_DIGEST'])
    manifest, objects = load_archive(bundle)
    require(manifest['releaseId'] == RELEASE and manifest['contractDigest'] == digest(canonical(contract))
            and manifest['inventoryDigest'] == contract['spec']['inventory']['digest'])
    changed = {}
    for item in objects:
        name = item['metadata']['name']
        live = read(ex, 'StatefulSet', name)
        image = image_of(item)
        if image != image_of(live):
            require(ready(live), 'not replacing an already unhealthy agent')
            changed[name] = dict(image=image, uid=live['metadata']['uid'], generation=live['metadata']['generation'],
                                 specHash=digest(canonical(normalized(live)['spec'])))
    # A ready peer on this exact node is also proof of a cached immutable digest.
    for image in sorted({record['image'] for record in changed.values()}):
        mirrors = [o for o in objects if o['metadata']['name'] not in changed and image_of(o) == image]
        if not any(ready(peer) and image_of(peer) == image for peer in
                   (read(ex, 'StatefulSet', o['metadata']['name']) for o in mirrors)):
            warm(ex, image)
    (root / 'warm.json').write_text(json.dumps(changed))
    print('Verified R640 image availability for', sorted(changed))


class Restore(Executor):
    """Restore the changed workload only. Bind each attempt to its observed generation."""
    def __init__(self, name, baseline, op_id, **kwargs):
        super().__init__(**kwargs)
        self.name, self.baseline, self.op_id = name, baseline, op_id
        self.added_signer = False

    def failed_object(self):
        current = read(self, 'StatefulSet', self.name)
        meta = current['metadata']
        require(meta['uid'] == self.baseline['uid'] and meta['generation'] == self.baseline['generation'] + 1
                and meta['annotations']['delivery.re8ch.com/operation-id'] == self.op_id
                and image_of(current) == self.baseline['image']
                and digest(canonical(normalized(current, self.added_signer)['spec'])) == self.baseline['specHash'],
                'worker changed outside this image promotion')
        return current

    def apply(self, objects, field_manager, dry_run, force_objects=None, require_existing=False):
        require(require_existing and not force_objects)
        for obj in objects:
            if obj['metadata']['name'] != self.name:
                continue
            current = self.failed_object()
            require(not ready(current), 'worker recovered before rollback')
            obj['metadata'].update({k: current['metadata'][k] for k in ('uid', 'resourceVersion')})
            # Already CAS-bound. Do not refresh the version after conflict.
            super().apply([obj], field_manager, dry_run)

    def application_health(self, objects, timeout_seconds, checks=None):
        return self.wait_healthy(objects, min(300, timeout_seconds), checks)


def restore(root, contract):
    def load(file):
        return json.loads((root / file).read_text())
    original = load('state-cm.json')
    before = json.loads(original['data']['last-result.json'])
    operation = load('operation.json')
    result = load('result.json')
    changes = load('warm.json')
    if (len(changes) != 1 or result['health']['status'] != 'unhealthy' or
            before['health']['status'] != 'healthy' or operation['action'] != 'reconcile'):
        print('No confirmed single-worker failure with healthy predecessor')
        return
    name, = changes
    ex = Restore(name, changes[name], operation['operationId'])
    prior = accepted_bundle(root / 'state-cm.json', CONTRACT)
    prior_state = json.loads(original['data']['accepted-state.json'])
    require(before['operationId'] == prior_state['lastOperationId'] and before['observedDigest'] == prior['digest']
            and operation['previousApprovedDigest'] == prior['digest'] and operation['releaseId'] == RELEASE)
    directory = root / 'recovery'
    old = pull(ex, contract, directory, prior['reference'], prior['digest'])
    current = root / 'pulled/release.bundle'
    require(digest(old.read_bytes()) == prior_state['payloadDigest'] and
            digest(current.read_bytes()) == operation['bundle']['payloadDigest'])
    _, old_objects = load_archive(old)
    _, new_objects = load_archive(current)
    old_map = {o['metadata']['name']: o for o in old_objects}
    new_map = {o['metadata']['name']: o for o in new_objects}
    require(name in old_map and name in new_map and image_of(old_map[name]) != image_of(new_map[name]))
    ex.added_signer = not signer_entries(old_map[name]) and bool(signer_entries(new_map[name]))
    require(old_map.keys() == new_map.keys() and {k for k in old_map if old_map[k] != new_map[k]} == {name}
            and normalized(old_map[name]) == normalized(new_map[name], ex.added_signer),
            'rollback requires an image change with at most one worker signer addition')
    live = ex.failed_object()
    if ready(live):
        print('Worker already recovered')
        return
    require(live.get('status', {}).get('observedGeneration') == live['metadata']['generation'],
            'rollout observation is stale')
    cm_name = state_configmap_name(RELEASE)
    cm = read(ex, 'ConfigMap', cm_name)
    state = json.loads(cm['data']['accepted-state.json'])
    require(cm['metadata']['uid'] == original['metadata']['uid'] and json.loads(cm['data']['last-result.json']) == result
            and state == load('executor-state/state/' + RELEASE + '.json')
            and state['lastOperationId'] == result['operationId'] == operation['operationId']
            and state['requestDigest'] == digest(canonical(operation))
            and state['appliedDigest'] == operation['bundle']['digest'])
    snapshot = directory / 'cm.json'
    snapshot.write_text(json.dumps(cm))
    hydrate(snapshot, directory, RELEASE)
    request(CONTRACT, directory / 'bundle-metadata.json', directory, prior['reference'], prior['digest'],
            directory / 'request.json', action='rollback')
    recovery = load('recovery/request.json')
    recovery['approvalRef'] = 'github://8iops/agent-gitops/commit/' + os.environ['GITHUB_SHA']
    receipt = ex.reconcile(contract, recovery, old, directory, current_bundle_path=current, rollback_stages={'runtime'})
    path = root / 'rollback.json'
    path.write_text(json.dumps(receipt))
    patch = directory / 'patch.json'
    state_patch(snapshot, directory, RELEASE, path, patch)
    value = json.loads(patch.read_text())
    value['metadata']['uid'] = cm['metadata']['uid']
    ex.command(['kubectl', 'patch', 'configmap', cm_name, '-n', NS, '--type=merge', '--patch-file=/dev/stdin'],
               json.dumps(value))
    print('Centurion rollback:', receipt['outcome'])


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('mode', choices=['prepare', 'restore'])
    args = parser.parse_args()
    root = Path(os.environ['RUNNER_TEMP'])
    spec = yaml.safe_load(CONTRACT.read_text())
    if args.mode == 'prepare':
        prepare(root, spec, Executor())
    else:
        restore(root, spec)
