"""A real signed-inventory executor with fake registry and Kubernetes I/O."""
import copy
import json
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml

from test_ssa_release_executor import ROOT, compile_bundle, digest
import centurion_guard as guard

NAME = 'centurion-zenith'
CONTRACT = yaml.safe_load((ROOT / guard.CONTRACT).read_text())
OLD = 'ghcr.io/8iops/agent-town-runtime@sha256:' + 'c' * 64
NEW = 'ghcr.io/8iops/agent-town-runtime@sha256:' + 'e' * 64


def cache():
    return dict(kind='Deployment', metadata=dict(name=guard.CACHE, namespace=guard.NS, uid='uid',
                resourceVersion='55', generation=1), spec=dict(replicas=1, template=dict(spec=dict(
                    automountServiceAccountToken=False, nodeSelector={'kubernetes.io/hostname': 'r640'},
                    containers=[dict(name='cache', image=OLD,
                        command=['python3', '-I', '-c', 'import time;time.sleep(2147483647)'])]))),
                status=dict(replicas=1, readyReplicas=1, availableReplicas=1, updatedReplicas=1, observedGeneration=1))


@pytest.mark.parametrize('failure', ['', 'timeout', 'drift', 'mount', 'old'])
def test_warm(monkeypatch, failure):
    monkeypatch.delenv('CLOUD_SSA_WRITER_PROTOCOL', raising=False)
    live = cache()
    calls = []
    if failure == 'mount':
        live['spec']['template']['spec']['volumes'] = [{'name': 'unexpected'}]

    def command(argv, body):
        calls.append(argv)
        patch = json.loads(body)
        assert patch['metadata']['uid'] == 'uid' and patch['metadata']['resourceVersion'] == '55'
        assert patch['spec'] == {'template': {'spec': {'containers': [{'name': 'cache', 'image': NEW}]}}}
        output = copy.deepcopy(live)
        output['spec']['template']['spec']['containers'][0]['image'] = NEW
        if failure == 'drift':
            output['spec']['replicas'] = 2
        if '--dry-run=server' not in argv and failure != 'old':
            live.update(output)
        return SimpleNamespace(stdout=json.dumps(output))

    ex = SimpleNamespace(command=command, wait_healthy=lambda *args: (failure != 'timeout', ''))
    monkeypatch.setattr(guard, 'read', lambda *args: live)
    if failure:
        with pytest.raises(guard.Rejected):
            guard.warm(ex, NEW)
    else:
        guard.warm(ex, NEW)
        assert guard.cache_image(live) == NEW
    assert len(calls) == {'mount': 0, 'drift': 1}.get(failure, 2)


def test_workflow():
    workflow = yaml.safe_load((ROOT / '.github/workflows/static-release.yml').read_text())
    steps = workflow['jobs']['execute']['steps']
    warm = next(step for step in steps if 'centurion_guard.py prepare' in step.get('run', ''))
    recover = next(step for step in steps if 'centurion_guard.py restore' in step.get('run', ''))
    assert steps.index(warm) < next(i for i, s in enumerate(steps) if s.get('name') == 'Project Centurion logins')
    assert "inputs.mode == 'publish'" in warm['if'] and "inputs.mode == 'publish'" in recover['if']
    assert "steps.persist_health.outcome == 'success'" in recover['if']
    assert 'shared_writer.py' in recover['run']


@pytest.mark.parametrize('case', ['restore', 'signer', 'race', 'recovered', 'unknown', 'unrelated', 'signature'])
def test_rollback_transaction(tmp_path, monkeypatch, case):
    monkeypatch.chdir(ROOT)
    for key, value in dict(GITHUB_REPOSITORY='8iops/agent-gitops', GITHUB_REF='refs/heads/main',
                           GITHUB_SHA='a' * 40, GITHUB_RUN_ID='123').items():
        monkeypatch.setenv(key, value)
    objects = list(yaml.safe_load_all((ROOT / 'releases' / guard.RELEASE / 'resources.yaml').read_text()))
    target = next(o for o in objects if o['metadata']['name'] == NAME)
    image = guard.image_of(target)
    old = json.loads(json.dumps(target).replace(image.split('@')[1], OLD.split('@')[1]))
    new = json.loads(json.dumps(target).replace(image.split('@')[1], NEW.split('@')[1]))
    if case == 'signer':
        for manifest in (old, new):
            for container, entry in guard.signer_entries(manifest):
                container['env'].remove(entry)
        tools = next(c for c in new['spec']['template']['spec']['containers'] if c['name'] == 'userhub-tools')
        tools['env'].append(dict(name=guard.SIGNER, valueFrom=dict(secretKeyRef=dict(
            name=NAME + '-login', key=guard.SIGNER))))
    cm = dict(kind='ConfigMap', metadata=dict(namespace=guard.NS, uid='cm-uid', resourceVersion='77',
              name=guard.state_configmap_name(guard.RELEASE)), data={})
    state = tmp_path / 'executor-state'
    storage = state / 'state' / (guard.RELEASE + '.json')
    applied = []
    signatures = []
    live = {}
    registry = {}

    def command(self, argv, stdin=None, **kwargs):
        def response(data):
            return SimpleNamespace(stdout=json.dumps(data), returncode=0)
        if argv[:2] == ['cosign', 'verify']:
            signatures.append(argv[-1])
            if case == 'signature':
                raise guard.Rejected('signature mismatch')
            return response({})
        if argv[:3] == ['gitops', 'artifact', 'pull']:
            bundle, meta = registry[argv[3].split('@')[-1]]
            d = Path(argv[-1])
            (d / 'release.bundle').write_bytes(bundle)
            (d / 'bundle-metadata.json').write_text(json.dumps(meta))
            return response({})
        if argv[:2] == ['kubectl', 'apply']:
            obj = json.loads(stdin)
            if '--dry-run=server' not in argv:
                applied.append(obj['metadata']['name'])
                live[obj['metadata']['name']] = obj
                obj['metadata']['generation'] = applied.count(obj['metadata']['name'])
                obj['status'] = dict(replicas=1, readyReplicas=1, availableReplicas=1, updatedReplicas=1,
                                     observedGeneration=obj['metadata']['generation'])
            return response(obj)
        if argv[:2] == ['kubectl', 'get']:
            if argv[2] == 'ConfigMap':
                return response(cm)
            if 'jsonpath' in argv[-1]:
                return SimpleNamespace(stdout='uid-' + argv[3] + ' 98', returncode=0)
            return response(live[argv[3]])
        assert argv[:3] == ['kubectl', 'patch', 'configmap']
        patch = json.loads(stdin)
        assert patch['metadata'] == dict(uid='cm-uid', resourceVersion='77')
        cm['data'].update(patch['data'])
        return response(cm)

    monkeypatch.setattr(guard.Executor, 'command', command)
    for index, obj in enumerate([old, new]):
        (tmp_path / 'state-cm.json').write_text(json.dumps(cm))
        guard.hydrate(tmp_path / 'state-cm.json', state, guard.RELEASE)
        if index:
            baseline = live[NAME]
            (tmp_path / 'warm.json').write_text(json.dumps({NAME: dict(image=NEW, uid='uid-' + NAME,
                generation=baseline['metadata']['generation'], specHash=digest(guard.canonical(guard.normalized(baseline)['spec'])))}))
        if index and case == 'unrelated':
            obj['metadata']['annotations']['example.com/extra'] = '1'
        data = [obj if item['metadata']['name'] == NAME else item for item in objects]
        archive, manifest = compile_bundle(CONTRACT, yaml.safe_dump_all(data).encode())
        meta = dict(payloadDigest=digest(archive), inventoryDigest=manifest['inventoryDigest'])
        registry[digest(archive)] = (archive, meta)
        folder = tmp_path / 'pulled'
        folder.mkdir(exist_ok=True)
        bundle = folder / 'release.bundle'
        bundle.write_bytes(archive)
        metadata = folder / 'bundle-metadata.json'
        metadata.write_text(json.dumps(meta))
        op = tmp_path / 'operation.json'
        guard.request(guard.CONTRACT, metadata, state, guard.REFERENCE, digest(archive), op)
        ex = guard.Executor()
        ex.apply_only = True
        result = ex.reconcile(CONTRACT, json.loads(op.read_text()), bundle, state, verify_signature=False)
        result['health'] = dict(status=('unknown' if case == 'unknown' else 'unhealthy') if index else 'healthy',
                                reason='fixture')
        (tmp_path / 'result.json').write_text(json.dumps(result))
        cm['data'] = {'accepted-state.json': storage.read_text(), 'last-result.json': json.dumps(result)}
    applied.clear()
    if case != 'recovered':
        live[NAME]['status']['readyReplicas'] = 0
    if case == 'race':
        live[NAME]['metadata']['generation'] += 1
    if case in ('race', 'unrelated', 'signature'):
        with pytest.raises(guard.Rejected):
            guard.restore(tmp_path, CONTRACT)
    else:
        guard.restore(tmp_path, CONTRACT)
    if case in ('restore', 'signer'):
        assert len(signatures) == 2
        assert applied == [NAME]
        assert guard.image_of(live[NAME]) == OLD
        assert json.loads(cm['data']['last-result.json'])['outcome'] == 'rolled-back'
    else:
        assert not applied


@pytest.mark.parametrize('case', ['duplicate', 'wrong-secret', 'literal', 'wrong-container', 'optional', 'wrong-key'])
def test_reject_other_signer_changes(case):
    entry = dict(name=guard.SIGNER, valueFrom=dict(secretKeyRef=dict(name=NAME + '-login', key=guard.SIGNER)))
    tools = dict(name='userhub-tools', env=[entry], image=NEW)
    item = dict(kind='StatefulSet', metadata=dict(name=NAME, namespace=guard.NS),
                spec=dict(template=dict(spec=dict(containers=[tools], nodeSelector={'kubernetes.io/hostname': 'r640'}))))
    if case == 'duplicate':
        tools['env'].append(entry)
    elif case == 'wrong-secret':
        entry['valueFrom']['secretKeyRef']['name'] = 'centurion-solaris-login'
    elif case == 'wrong-key':
        entry['valueFrom']['secretKeyRef']['key'] = 'GITHUB_APP_SIGNING_PEM'
    elif case == 'optional':
        entry['valueFrom']['secretKeyRef']['optional'] = True
    elif case == 'literal':
        entry['value'] = 'invalid'
    else:
        tools['name'] = 'other'
    with pytest.raises(guard.Rejected):
        guard.normalized(item, True)
