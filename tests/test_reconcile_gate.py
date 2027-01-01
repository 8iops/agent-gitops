from pathlib import Path
import sys

import pytest
import yaml

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'operations/releases'))
from profile import GROUP, REPLAY_WORKFLOW, ROOT, scheduled_replay_matrix
from reconcile_gate import allows, check, denied_permissions

WORKFLOW = (ROOT / REPLAY_WORKFLOW).read_text()
ENTRY = [{'release-id': 'sample', 'namespace': 'example'}]
STATE = {'apiGroups': [''], 'resources': ['configmaps'], 'resourceNames': ['ssa-state-sample'],
         'verbs': ['get', 'patch']}


def write(root, rules, namespace='example', kind='Role', group=GROUP):
    metadata = {'name': 'sample', **({'namespace': namespace} if kind == 'Role' else {})}
    api = 'rbac.authorization.k8s.io'
    (root / 'access.yaml').write_text(yaml.safe_dump_all([
        {'apiVersion': api + '/v1', 'kind': kind, 'metadata': metadata, 'rules': rules},
        {'apiVersion': api + '/v1', 'kind': kind + 'Binding', 'metadata': metadata,
         'roleRef': {'apiGroup': api, 'kind': kind, 'name': 'sample'},
         'subjects': [{'apiGroup': api, 'kind': 'Group', 'name': group}]}]))


def test_this_repository_passes():
    assert check(ROOT, WORKFLOW, scheduled_replay_matrix()) == []


def test_denials_come_from_the_reconcile_job():
    assert ('configmap-create', 'create', 'configmaps') in denied_permissions(WORKFLOW)
    assert ('pod-log', 'get', 'pods/log') in denied_permissions(WORKFLOW)
    assert len(denied_permissions(WORKFLOW)) == WORKFLOW.count(' no ')
    with pytest.raises(ValueError):
        denied_permissions('')


@pytest.mark.parametrize('rule', [
    {'apiGroups': [''], 'resources': ['configmaps', 'services'], 'verbs': ['create']},
    {'apiGroups': [''], 'resources': ['secrets'], 'verbs': ['get']},
    {'apiGroups': ['*'], 'resources': ['*'], 'verbs': ['*']},
])
@pytest.mark.parametrize('kind', ['Role', 'ClusterRole'])
def test_grant_that_stops_reconcile_is_rejected(tmp_path, rule, kind):
    write(tmp_path, [STATE, rule], kind=kind)
    assert check(tmp_path, WORKFLOW, ENTRY)


def test_harmless_grants_pass(tmp_path):
    named = {'apiGroups': [''], 'resources': ['secrets'], 'resourceNames': ['one'], 'verbs': ['get']}
    write(tmp_path, [STATE, named, {'apiGroups': [''], 'resources': ['services'], 'verbs': ['create']}])
    assert check(tmp_path, WORKFLOW, ENTRY) == []


@pytest.mark.parametrize('options', [{'namespace': 'other'}, {'group': 'another'}])
def test_scheduled_release_needs_a_readable_state(tmp_path, options):
    write(tmp_path, [STATE], **options)
    assert 'ssa-state-sample' in check(tmp_path, WORKFLOW, ENTRY)[0]


def test_named_rule_does_not_answer_an_unnamed_review():
    assert allows(STATE, 'get', 'configmaps', 'ssa-state-sample')
    assert not allows(STATE, 'get', 'configmaps')


def test_gate_runs_in_the_required_check():
    workflow = yaml.safe_load((ROOT / '.github/workflows/validate.yml').read_text())
    assert any('operations/releases/reconcile_gate.py' in step.get('run', '')
               for step in workflow['jobs']['render']['steps'])
