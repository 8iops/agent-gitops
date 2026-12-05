import copy
import json
import subprocess

import pytest
import yaml
from jsonschema.exceptions import ValidationError
import test_ssa_release_executor as base
import persist_observed_result as subject


def fixture(tmp_path, health='healthy'):
    contract, operation, bundle = base.prepare(tmp_path)
    ex = base.executor.Executor(runner=base.Runner(), now=lambda: base.NOW)
    ex.apply_only = True
    before = ex.reconcile(contract, operation, bundle, tmp_path/'executor-state', verify_signature=False)
    state = json.loads((tmp_path/'executor-state/state/demo.json').read_text())
    result = copy.deepcopy(before)
    result['health'] = {'status': health, 'reason': 'observed'}
    cm = {'metadata': {'name': subject.state_configmap_name('demo'), 'namespace': contract['spec']['target']['namespace'], 'uid': 'fixture-uid', 'resourceVersion': '7'},
          'data': {'accepted-state.json': json.dumps(state), 'last-result.json': json.dumps(before), 'unrelated': 'preserved'}}
    for name, value in [('operation', operation), ('apply-result', before), ('result', result), ('state-cm', cm), ('observation', {'releaseId': 'demo', 'digest': before['observedDigest'], 'health': {'status': 'degraded' if health == 'unhealthy' else health, 'reason': 'observed'}})]:
        (tmp_path/(name+'.json')).write_text(json.dumps(value))
    return contract, cm, result


class Cluster:
    def __init__(self, cm, conflict=False):
        self.cm = copy.deepcopy(cm)
        self.calls = []
        self.conflict = conflict

    def command(self, argv, stdin=None, timeout=60, redact=False):
        self.calls.append(argv)
        if argv[:2] == ['kubectl', 'get']:
            return subprocess.CompletedProcess(argv, 0, json.dumps(self.cm), '')
        assert argv[:2] == ['kubectl', 'patch']
        patch = json.loads(stdin)
        assert set(patch['data']) == {'last-result.json'}
        assert patch['metadata'] == {k: self.cm['metadata'][k] for k in ('uid', 'resourceVersion')}
        if self.conflict:
            raise RuntimeError('Conflict')
        self.cm['data'].update(patch['data'])
        return subprocess.CompletedProcess(argv, 0, json.dumps(self.cm), '')


@pytest.mark.parametrize('health', ['healthy', 'unhealthy', 'unknown'])
def test_same_operation_final_health_and_other_data_preserved(tmp_path, health):
    contract, cm, result = fixture(tmp_path, health)
    cluster = Cluster(cm)
    assert subject.persist(tmp_path, contract, cluster)
    assert json.loads(cluster.cm['data']['last-result.json']) == result
    assert cluster.cm['data']['accepted-state.json'] == cm['data']['accepted-state.json']
    assert cluster.cm['data']['unrelated'] == 'preserved'
    assert not subject.persist(tmp_path, contract, cluster)  # exact completion is idempotent


@pytest.mark.parametrize('field', ['operation', 'digest', 'request', 'state', 'uid', 'other-observation'])
def test_stale_or_foreign_checkpoint_cannot_be_overwritten(tmp_path, field):
    contract, cm, _ = fixture(tmp_path)
    if field == 'uid':
        cm['metadata']['uid'] = 'recreated'
    elif field == 'state':
        state = json.loads(cm['data']['accepted-state.json']); state['sequence'] += 1
        cm['data']['accepted-state.json'] = json.dumps(state)
    else:
        result = json.loads(cm['data']['last-result.json'])
        key = {'operation': 'operationId', 'digest': 'observedDigest', 'request': 'requestDigest'}.get(field)
        if key:
            result[key] = 'changed'
        else:
            result['health'] = {'status': 'unknown', 'reason': 'newer observation'}
        cm['data']['last-result.json'] = json.dumps(result)
    cluster = Cluster(cm)
    with pytest.raises(ValueError):
        subject.persist(tmp_path, contract, cluster)
    assert all(call[1] != 'patch' for call in cluster.calls)


def test_cas_conflict_is_not_retried_or_reported_success(tmp_path):
    contract, cm, _ = fixture(tmp_path)
    cluster = Cluster(cm, conflict=True)
    with pytest.raises(RuntimeError, match='Conflict'):
        subject.persist(tmp_path, contract, cluster)
    assert len([c for c in cluster.calls if c[1] == 'patch']) == 1


@pytest.mark.parametrize('field', ['operationId', 'approvedDigest', 'inventoryDigest', 'outcome'])
def test_observer_cannot_change_application_identity_or_outcome(tmp_path, field):
    contract, cm, _ = fixture(tmp_path)
    path = tmp_path/'result.json'; value = json.loads(path.read_text())
    value[field] = ('failed' if field == 'outcome' else value[field][::-1])
    path.write_text(json.dumps(value))
    cluster = Cluster(cm)
    with pytest.raises((ValueError, ValidationError)):
        subject.persist(tmp_path, contract, cluster)
    assert not cluster.calls


def test_absent_receipt_cannot_initialize_state(tmp_path):
    contract, cm, _ = fixture(tmp_path)
    (tmp_path/'apply-result.json').unlink()
    cluster = Cluster(cm)
    with pytest.raises(FileNotFoundError): subject.persist(tmp_path, contract, cluster)
    assert not cluster.calls


def test_workflow_observes_before_final_cas_and_does_not_finalize_dryrun():
    from pathlib import Path
    workflow = yaml.safe_load((Path(__file__).parents[1]/'.github/workflows/static-release.yml').read_text())
    steps = workflow['jobs']['execute']['steps']
    observe = next(i for i, s in enumerate(steps) if s.get('name') == 'Observe runtime health (read-only)')
    finalize = next(i for i, s in enumerate(steps) if s.get('name') == 'Persist final observed receipt through bounded writer')
    assert finalize > observe
    assert steps[finalize]['if'] == "always() && steps.reconcile.outcome == 'success'"
    assert 'shared_writer.py --contract' in steps[finalize]['run']
    assert 'refresh_kubeconfig.py' in steps[finalize]['run']
    for job in ('dry-run', 'observe'):
        assert 'persist_observed_result.py' not in str(workflow['jobs'].get(job, {}))


def test_real_executor_subprocess_delivers_patch_on_stdin(tmp_path, monkeypatch):
    """Exercise the production command signature and actual OS stdin boundary."""
    import os
    from ssa_executor import Executor
    contract, cm, result = fixture(tmp_path, 'unhealthy')
    cluster_path = tmp_path/'cluster.json'; cluster_path.write_text(json.dumps(cm))
    executable = tmp_path/'bin/kubectl'; executable.parent.mkdir()
    executable.write_text('''#!/usr/bin/env python3
import json,os,pathlib,sys
p=pathlib.Path(os.environ['FAKE_CLUSTER'])
cm=json.loads(p.read_text())
if sys.argv[1] == 'get':
 print(json.dumps(cm))
elif sys.argv[1] == 'patch':
 patch=json.load(sys.stdin)
 assert set(patch['data']) == {'last-result.json'}
 assert patch['metadata'] == {k:cm['metadata'][k] for k in ('uid','resourceVersion')}
 cm['data'].update(patch['data']);cm['metadata']['resourceVersion']='8'
 p.write_text(json.dumps(cm));print(json.dumps(cm))
else:
 sys.exit(9)
''')
    executable.chmod(0o755)
    monkeypatch.setenv('PATH', str(executable.parent)+os.pathsep+os.environ['PATH'])
    monkeypatch.setenv('FAKE_CLUSTER', str(cluster_path))
    monkeypatch.delenv('ACTIONS_ID_TOKEN_REQUEST_URL', raising=False)
    assert subject.persist(tmp_path, contract, Executor())
    saved = json.loads(cluster_path.read_text())
    assert json.loads(saved['data']['last-result.json']) == result
    assert saved['data']['unrelated'] == cm['data']['unrelated']
    assert saved['data']['accepted-state.json'] == cm['data']['accepted-state.json']
    assert saved['metadata']['resourceVersion'] == '8'


@pytest.mark.parametrize('race', [False, True])
def test_local_kind_real_executor_configmap_cas(tmp_path, monkeypatch, race):
    import os
    import uuid
    from ssa_executor import Executor, Rejected
    if os.environ.get('LOCAL_KIND_660') != 'true':
        pytest.skip('explicit local-kind API fixture; not CI runtime evidence')
    cluster = 'codex-4140-handoff-control-plane'
    namespace = 'receipt-660-' + uuid.uuid4().hex[:10]
    prefix = ['docker', 'exec', '-i', cluster, 'kubectl']
    def call(args, **kwargs):
        return subprocess.run(prefix+args, text=True, capture_output=True, check=True, **kwargs)
    call(['create', 'namespace', namespace])
    try:
        contract, cm, result = fixture(tmp_path, 'unknown')
        contract['spec']['target']['namespace'] = namespace
        cm['metadata'] = {'name': cm['metadata']['name'], 'namespace': namespace}
        cm.update(apiVersion='v1', kind='ConfigMap')
        cm = json.loads(call(['create', '-f', '-', '-o', 'json'], input=json.dumps(cm)).stdout)
        (tmp_path/'state-cm.json').write_text(json.dumps(cm))
        monkeypatch.delenv('ACTIONS_ID_TOKEN_REQUEST_URL', raising=False)
        commands = []
        def runner(argv, **kwargs):
            assert argv[:1] == ['kubectl']
            commands.append(argv)
            if race and argv[1] == 'patch':
                # A concurrent writer advances RV after the helper's GET.
                call(['annotate', 'cm', cm['metadata']['name'], '-n', namespace, 'fixture-race=true'])
            return subprocess.run(prefix+argv[1:], **kwargs)
        executor = Executor(runner=runner)
        if race:
            with pytest.raises(Rejected): subject.persist(tmp_path, contract, executor)
        else:
            assert subject.persist(tmp_path, contract, executor)
        saved = json.loads(call(['get', 'cm', cm['metadata']['name'], '-n', namespace, '-o', 'json']).stdout)
        assert saved['data']['unrelated'] == cm['data']['unrelated']
        assert saved['data']['accepted-state.json'] == cm['data']['accepted-state.json']
        assert json.loads(saved['data']['last-result.json']) == (json.loads(cm['data']['last-result.json']) if race else result)
        assert len([c for c in commands if c[1] == 'patch']) == 1
    finally:
        call(['delete', 'namespace', namespace, '--wait=true', '--timeout=60s'])
