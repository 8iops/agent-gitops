import json
from pathlib import Path

import yaml

ROOT = Path(__file__).parents[1]


def test_custody_route_and_cube_ingress_are_exact():
    route, *policies = yaml.safe_load_all(
        (ROOT / 'clusters/re8ch/agent-session-custody-transport.yaml').read_text())
    assert route['spec']['hostnames'] == ['tools.service.re8ch.com']
    assert route['spec']['parentRefs'] == [{'name': 're8ch-gateway-canary',
        'namespace': 'kube-system', 'sectionName': 'service-wildcard-https'}]
    assert route['spec']['rules'] == [{'matches': [{'path': {'type': 'Exact',
        'value': '/internal/agent-session-custody'}}, {'path': {'type': 'Exact',
        'value': '/internal/managed-agent-session-custody'}}, {'path': {'type': 'Exact',
        'value': '/internal/managed-agent-event'}, 'method': 'POST'}],
        'backendRefs': [{'name': 'tenant-api', 'port': 80}]}]
    for policy, component, port in zip(policies, ['api', 'cube-proxy'], [3000, 80]):
        assert policy['metadata']['namespace'] == 'cube-trial'
        spec = policy['spec']
        assert spec['podSelector']['matchLabels'] == {
            'app.kubernetes.io/instance': 'cube-recovery',
            'app.kubernetes.io/name': 'cube', 'app.kubernetes.io/component': component}
        assert spec['policyTypes'] == ['Ingress']
        assert spec['ingress'] == [{'from': [{'namespaceSelector': {'matchLabels': {
            'kubernetes.io/metadata.name': 'tenant-infrastructure'}},
            'podSelector': {'matchLabels': {'app': 'tenant-api'}}}],
            'ports': [{'protocol': 'TCP', 'port': port}]}]


def test_custody_targets_are_nonsecret_and_identical_in_exact_owner():
    patch = yaml.safe_load((ROOT / 'clusters/re8ch/agent-session-custody-env-patch.yaml').read_text())
    expected = patch['spec']['template']['spec']['containers'][0]['env'][0]
    deployment = yaml.safe_load((ROOT / 'releases/agent-runtime-exact-tenant-api-manager/tenant-api.yaml').read_text())
    actual = next(e for c in deployment['spec']['template']['spec']['containers']
                  for e in c.get('env', []) if e['name'] == expected['name'])
    assert actual == expected
    targets = json.loads(actual['value'])
    assert {t['instance'] for t in targets} == {'centurion-' + n for n in
        ['aurora', 'eclipse', 'magnetar', 'nebula', 'pulsar', 'quasar',
         'redshift', 'solaris', 'supernova', 'zenith',
         'folding', 'karstification', 'orogeny', 'sedimentation',
         'seismicity', 'subduction', 'uplift', 'volcanism']}
    assert len(targets) == 18
    assert len({t['target']['userId'] for t in targets}) == 18
    assert len({t['target']['runtimeUID'] for t in targets}) == 18
    assert len({t['target']['providerSandboxId'] for t in targets}) == 18
    assert all(set(t['target']) == {'userId', 'expectedEmail', 'organizationRef',
        'runtimeUID', 'providerSandboxId', 'agentManaged'} for t in targets)
    assert all(t['target']['organizationRef'] == 're8ch' and t['target']['agentManaged'] for t in targets)


def test_managed_service_role_stays_in_native_provider():
    deployment = yaml.safe_load((ROOT / 'releases/agent-runtime-exact-tenant-api-manager/tenant-api.yaml').read_text())
    runtime = next(c for c in deployment['spec']['template']['spec']['containers'] if c['name'] == 'runtime')
    env = next(e for e in runtime['env'] if e['name'] == 'MANAGED_ADMIN_AGENT_SERVICE_ROLE_KEY')
    assert env == {'name': 'MANAGED_ADMIN_AGENT_SERVICE_ROLE_KEY', 'valueFrom': {
        'secretKeyRef': {'name': 'tenant-provider-identity', 'key': 'service-role-key'}}}
    for obj in yaml.safe_load_all((ROOT / 'releases/agent-runtime-exact-agent-town-codex/resources.yaml').read_text()):
        if obj and obj['kind'] == 'Deployment':
            assert 'MANAGED_ADMIN_AGENT_SERVICE_ROLE_KEY' not in str(obj['spec']['template']['spec'])
