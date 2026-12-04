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

    def command(self, argv, **kwargs):
        self.calls.append(argv)
        if argv[:2] == ['kubectl', 'get']:
            return subprocess.CompletedProcess(argv, 0, json.dumps(self.cm), '')
        assert argv[:2] == ['kubectl', 'patch']
        patch = json.loads(kwargs['input'])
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
