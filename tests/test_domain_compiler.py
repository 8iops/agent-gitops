import importlib.util
import copy
import json
import sys
from pathlib import Path
import pytest
import yaml
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'operations/releases'))
import compile_domain as compiler


def test_independent_database_handoff_preserves_existing_role_and_force_boundary(monkeypatch):
    original_render = compiler.rendered
    namespace = 'tenant-infrastructure'
    extras = [obj('TenantServiceInstance', 'tenancy.re8ch.com/v1alpha1', namespace,
                  'another-database', spec={'lifecycle': 'Requested'}),
              obj('TenantServiceInstance', 'tenancy.re8ch.com/v1alpha1', 'different-namespace',
                  'catalog-read-adapter', spec={'lifecycle': 'Requested'})]
    def render(path):
        values = original_render(path)
        if path == ROOT/'clusters/re8ch':
            values.extend(copy.deepcopy(extras))
        return values
    monkeypatch.setattr(compiler, 'rendered', render)
    outputs = compiler.compile_outputs()
    name = 'agent-runtime-domain-tenant-infrastructure'
    contract = yaml.safe_load(outputs[ROOT/'contracts'/(name+'.yaml')])['spec']
    transfer = json.loads((ROOT/'operations/releases/authority-transfers.json').read_text())[namespace]
    assert contract['authorization']['requireExisting'] is True
    assert contract['authorization']['fieldManager'] == transfer['fieldManager']
    assert contract['authorization']['forceConflictObjects'] == transfer['forceConflictObjects']
    assert {'catalog-read-adapter', 'runtime-source-broker'} <= set(contract['authorization']['objectNames'])
    items = list(yaml.safe_load_all(outputs[ROOT/'releases'/name/'resources.yaml']))
    for instance in items:
        if instance['kind']=='TenantServiceInstance' and instance['metadata']['name'] in {'catalog-read-adapter','runtime-source-broker'}:
            assert instance['metadata']['labels']['delivery.re8ch.com/initial-profile']=='initial-independent-runtime-inventory'
            assert instance['metadata']['annotations']['credentials.re8ch.com/rotation']=='1'
    access = list(yaml.safe_load_all(outputs[ROOT/'operations/releases/domain-access.yaml']))
    role = next(x for x in access if x['kind']=='Role' and x['metadata']['name']==name)
    tsi_rule = next(r for r in role['rules'] if r['resources']==['tenantserviceinstances'])
    assert tsi_rule['resourceNames']==['another-database','mcp-catalog-runtime']
    other = next(x for x in access if x['kind']=='Role' and x['metadata']['namespace']=='different-namespace')
    assert any('catalog-read-adapter' in r.get('resourceNames',[]) for r in other['rules'])

def obj(kind='ConfigMap',api='v1',namespace='demo',name='demo',**extra):
    d={'apiVersion':api,'kind':kind,'metadata':{'name':name}}
    if namespace:d['metadata']['namespace']=namespace
    d.update(extra)
    return d

@pytest.mark.parametrize('item,reason',[
    (obj('Role','rbac.authorization.k8s.io/v1'),'platform-owned-rbac'),
    (obj('RoleBinding','rbac.authorization.k8s.io/v1'),'platform-owned-rbac'),
    (obj('Job','batch/v1'),'one-shot-job-platform-owned'),
    (obj('Secret',data={'token':'not-a-real-credential'}),'secret-provisioning'),
    (obj(data={'config':'ENC[AES256_GCM,data:opaque]'}),'restricted-cloud-decryption'),
    (obj('Namespace',namespace=None),'cluster-scoped-bootstrap'),
    (obj('Deployment','apps/v1',spec={'template':{'spec':{'containers':[{'name':'app','image':'repo/app:latest'}]}}}),'image-digest-required'),
    (obj('Unregistered','unregistered.example/v1'),'custom-resource-access-required'),
])
def test_unpublishable_objects_are_visible_deferred_work(item,reason):
    assert compiler.classify(item,set())==reason

def test_existing_release_remains_single_writer():
    item=obj();ident=compiler.object_identity(item)
    assert compiler.classify(item,{ident})=='existing-release-contract'
    assert compiler.classify(item,set()) is None

@pytest.mark.parametrize('api,kind',[
    ('helm.toolkit.fluxcd.io/v2','HelmRelease'),
    ('source.toolkit.fluxcd.io/v1','OCIRepository'),
    ('kustomize.toolkit.fluxcd.io/v1','Kustomization'),
])
def test_flux_control_resources_are_rejected(api,kind):
    with pytest.raises(ValueError, match='Flux control resource is forbidden'):
        compiler.classify(obj(kind,api),set())

def test_long_namespace_names_do_not_collide():
    names=[compiler.release_name('a'*56+suffix) for suffix in ['-first','-other']]
    assert len(set(names))==2
    assert all(len(name)<=63 for name in names)


def test_runtime_profiles_cannot_write_rbac_or_escalate():
    import yaml
    access=list(yaml.safe_load_all((ROOT/'operations/releases/domain-access.yaml').read_text()))
    for role in access:
        if role['kind']!='Role':continue
        for rule in role['rules']:
            assert 'rbac.authorization.k8s.io' not in rule['apiGroups']
            assert not {'bind','escalate','impersonate'} & set(rule['verbs'])


def test_tenant_runtime_observation_is_namespace_bounded_and_read_only():
    import yaml
    access=list(yaml.safe_load_all((ROOT/'operations/releases/domain-access.yaml').read_text()))
    role=next(item for item in access if item['kind']=='Role'
              and item['metadata']['name']=='agent-runtime-domain-tenant-infrastructure')
    diagnostic={(tuple(rule['apiGroups']),tuple(rule['resources']),tuple(rule['verbs']))
                for rule in role['rules'] if not rule.get('resourceNames')}
    assert (('',),('pods','events'),('get','list')) in diagnostic
    assert (('apps',),('replicasets',),('get','list')) in diagnostic
    assert role['metadata']['namespace']=='tenant-infrastructure'

def test_production_root_contains_only_native_delivery_objects():
    objects=compiler.rendered(ROOT/'clusters/re8ch')
    assert not [item for item in objects if compiler.group(item) in compiler.FLUX_GROUPS]
    identities={compiler.object_identity(item) for item in objects}
    assert 'apps/Deployment/api-conformance-system/api-conformance-controller' in identities

def test_toolhive_operator_is_a_digest_locked_native_release():
    contract=yaml.safe_load((ROOT/'contracts/agent-runtime-toolhive-operator.yaml').read_text())
    source=contract['spec']['source']
    assert source['chartOCI'].endswith('@sha256:4881731dd7ceaf0fefcdecdb23b1c87d16b1f60fe8aa5ee75304fd33f4fa4d22')
    rendered=compiler.rendered(ROOT/source['path'])
    identities={compiler.object_identity(item) for item in rendered}
    assert 'apps/Deployment/toolhive-system/toolhive-operator' in identities
    assert not [item for item in rendered if compiler.group(item) in compiler.FLUX_GROUPS]


def test_cube_ingress_stays_with_session_bootstrap_until_transfer():
    _, *policies = yaml.safe_load_all(
        (ROOT / 'clusters/re8ch/agent-session-custody-transport.yaml').read_text())
    assert {compiler.object_identity(p) for p in policies} == compiler.CUSTODY_BOOTSTRAP_POLICIES
    for policy in policies:
        assert compiler.classify(policy, set()) == 'agent-session-bootstrap-owned'
        assert compiler.classify(policy, {compiler.object_identity(policy)}) == 'existing-release-contract'
        other = copy.deepcopy(policy)
        other['metadata']['namespace'] = 'other'
        assert compiler.classify(other, set()) is None
    ordinary = obj('NetworkPolicy', 'networking.k8s.io/v1', 'cube-trial', 'cube-recovery-internal')
    assert compiler.classify(ordinary, set()) is None


def test_cube_release_neither_adopts_nor_prunes_bootstrap_ingress():
    release = 'agent-runtime-domain-cube-trial'
    spec = yaml.safe_load((ROOT / 'contracts' / (release + '.yaml')).read_text())['spec']
    resources = yaml.safe_load_all((ROOT / spec['source']['path'] / 'resources.yaml').read_text())
    identities = {compiler.object_identity(resource) for resource in resources}
    excluded = compiler.CUSTODY_BOOTSTRAP_POLICIES
    assert not identities & excluded
    assert not set(spec['lifecycle']['deletionAllowlist']) & excluded
    assert not set(spec['authorization']['forceConflictObjects']) & excluded
    assert not spec['lifecycle']['prune']
    assert 'apps/DaemonSet/cube-trial/cube-recovery-node-installer' in identities
    access = yaml.safe_load_all((ROOT / 'operations/releases/domain-access.yaml').read_text())
    role = next(d for d in access if d['kind'] == 'Role' and d['metadata']['name'] == release)
    allowed = {name for rule in role['rules'] for name in rule['resourceNames']}
    assert not allowed & {identity.split('/')[-1] for identity in excluded}
