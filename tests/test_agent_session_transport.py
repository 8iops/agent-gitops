import json
import re
import uuid

import pytest
from pathlib import Path

import yaml

ROOT = Path(__file__).parents[1]


def test_custody_route_and_cube_ingress_are_exact():
    route, *policies = yaml.safe_load_all(
        (ROOT / 'clusters/re8ch/agent-session-custody-transport.yaml').read_text())
    assert route['spec']['hostnames'] == ['tools.service.re8ch.com']
    assert route['spec']['parentRefs'] == [{'name': 're8ch-gateway-canary',
        'namespace': 'kube-system', 'sectionName': 'service-wildcard-https'}]
    exact = ROOT / 'releases/agent-runtime-exact-agent-custody-route/resources.yaml'
    assert yaml.safe_load(exact.read_text()) == route
    independent, legacy = route['spec']['rules']
    assert independent == {
        'matches': [{
            'method': 'POST',
            'path': {'type': 'Exact', 'value': '/internal/agent-session-custody'},
            'headers': [{'type': 'Exact', 'name': 'X-RE8CH-Enrollment-Receiver',
                         'value': 'independent-v1'}],
        }],
        'backendRefs': [{'name': 'session-custody', 'port': 80}],
    }
    assert [legacy] == [{'matches': [{'path': {'type': 'Exact',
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


def unique_fields(pairs):
    if len(dict(pairs)) != len(pairs):
        raise ValueError('duplicate custody field')
    return dict(pairs)


def valid_registration(raw, names):
    try:
        targets = json.loads(raw, object_pairs_hook=unique_fields)
        if not isinstance(targets, list) or len(targets) != len(names):
            return False
        seen = set()
        for row in targets:
            if set(row) - {'instance', 'mailboxInstance', 'target'}:
                return False
            agent = row['instance']
            if agent not in names:
                return False
            target = row['target']
            if set(target) != {'userId', 'expectedEmail', 'organizationRef',
                               'runtimeUID', 'providerSandboxId', 'agentManaged'}:
                return False
            if target['organizationRef'] != 're8ch' or target['agentManaged'] is not True:
                return False
            if target['expectedEmail'] != agent.removeprefix('centurion-') + '@re8ch.com':
                return False
            for field in ('userId', 'runtimeUID'):
                parsed = uuid.UUID(target[field])
                if not parsed.int or str(parsed) != target[field]:
                    return False
            if not re.fullmatch('[A-Za-z0-9_-]{1,128}', target['providerSandboxId']):
                return False
            identities = {'instance': agent, **{k: target[k] for k in
                          ('userId', 'runtimeUID', 'providerSandboxId')}}
            if 'mailboxInstance' in row:
                if not re.fullmatch('[a-z0-9-]{1,63}', row['mailboxInstance']):
                    return False
                identities['mailboxInstance'] = row['mailboxInstance']
            if seen.intersection(identities.items()):
                return False
            seen.update(identities.items())
        return True
    except (ValueError, TypeError, KeyError, AttributeError):
        return False


def test_custody_targets_are_nonsecret_and_identical_in_exact_owner():
    expected_names = {'centurion-' + n for n in
        ['aurora', 'eclipse', 'magnetar', 'nebula', 'pulsar', 'quasar',
         'redshift', 'solaris', 'supernova', 'zenith',
         'folding', 'karstification', 'orogeny', 'sedimentation',
         'seismicity', 'subduction', 'uplift', 'volcanism']}
    values = []
    for file in ('clusters/re8ch/agent-session-custody-env-patch.yaml',
                 'releases/agent-runtime-exact-tenant-api-manager/tenant-api.yaml'):
        doc = yaml.safe_load((ROOT / file).read_text())
        values.extend(e for c in doc['spec']['template']['spec']['containers']
                      if c['name'] == 'runtime' for e in c.get('env', [])
                      if e['name'] == 'AGENT_SESSION_CUSTODY_TARGETS')
        if len(values) != (1 if file.startswith('clusters/') else 2):
            pytest.fail('expected one target declaration per runtime', pytrace=False)
    # Avoid assertion introspection dumping customer mappings on a mismatch.
    if values[0] != values[1] or not valid_registration(values[0].get('value'), expected_names):
        pytest.fail('custody registration mismatch', pytrace=False)


def test_registration_rejects_misbound_or_ambiguous_targets():
    row = {'instance': 'centurion-demo', 'target': {
        'userId': str(uuid.UUID(int=1)), 'runtimeUID': str(uuid.UUID(int=2)),
        'agentManaged': True, 'organizationRef': 're8ch',
        'expectedEmail': 'demo@re8ch.com', 'providerSandboxId': 'demo'}}
    names = {row['instance']}
    raw = json.dumps([row])
    assert valid_registration(raw, names)
    for invalid in (raw.replace('demo@', 'other@'), raw.replace('true', '1'),
                    raw.replace('re8ch"', 'admin"'), raw.replace('{', '{"instance":"x",', 1),
                    raw.replace('{', '{"extra":"x",', 1)):
        assert not valid_registration(invalid, names)


def test_managed_service_role_stays_in_native_provider():
    deployment = yaml.safe_load((ROOT / 'releases/agent-runtime-exact-tenant-api-manager/tenant-api.yaml').read_text())
    runtime = next(c for c in deployment['spec']['template']['spec']['containers'] if c['name'] == 'runtime')
    env = next(e for e in runtime['env'] if e['name'] == 'MANAGED_ADMIN_AGENT_SERVICE_ROLE_KEY')
    assert env == {'name': 'MANAGED_ADMIN_AGENT_SERVICE_ROLE_KEY', 'valueFrom': {
        'secretKeyRef': {'name': 'tenant-provider-identity', 'key': 'service-role-key'}}}
    for obj in yaml.safe_load_all((ROOT / 'releases/agent-runtime-exact-agent-town-codex/resources.yaml').read_text()):
        if obj and obj['kind'] == 'Deployment':
            assert 'MANAGED_ADMIN_AGENT_SERVICE_ROLE_KEY' not in str(obj['spec']['template']['spec'])
