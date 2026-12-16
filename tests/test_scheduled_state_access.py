from pathlib import Path
import sys
import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'operations/releases'))
from operation_materialize import state_configmap_name


def test_only_two_named_reads_on_scheduled_state():
    source = ROOT / 'operations/releases'
    docs = list(yaml.safe_load_all((source / 'scheduled-state-read-access.yaml').read_text()))
    scope = yaml.safe_load((source / 'scheduled-reconcile.yaml').read_text())['spec']['releases']
    releases = ('agent-runtime-exact-api-conformance-runner-bootstrap', 'agent-runtime-tenant-crd-authority')
    group = 'rbac.authorization.k8s.io'
    assert len(docs) == 4
    for release, role, binding in zip(releases, docs[::2], docs[1::2]):
        assert release in scope
        contract = yaml.safe_load((ROOT / 'contracts' / (release + '.yaml')).read_text())
        target = contract['spec']['target']
        assert target['cluster'] == 're8ch'
        name = 'agent-runtime-scheduled-state-reader'
        base = dict(apiVersion=group + '/v1', metadata=dict(name=name, namespace=target['namespace']))
        assert role == dict(base, kind='Role', rules=[dict(
            apiGroups=[''], resources=['configmaps'], verbs=['get'],
            resourceNames=[state_configmap_name(release)])])
        assert binding == dict(base, kind='RoleBinding',
            roleRef=dict(apiGroup=group, kind='Role', name=name),
            subjects=[dict(apiGroup=group, kind='Group', name='re8ch:release-executor:agent-runtime')])
