"""Selection is a non-executable declaration, never authority or silent pruning."""
import copy
import importlib.util
import json
from pathlib import Path
import subprocess
import sys

import jsonschema
import pytest

ROOT = Path(__file__).resolve().parents[1]
BASE = ROOT / 'modules/8i/components'
s = importlib.util.spec_from_file_location('selection', ROOT / 'operations/modules/selection.py')
resolver = importlib.util.module_from_spec(s)
s.loader.exec_module(resolver)


def selection(customer='re8ch'):
    return json.loads((BASE / 'customers' / f'{customer}.json').read_text())


def installed(mode='managed', component='toolhive'):
    return {'schemaVersion': 1, 'customerId': 're8ch', 'modules': [{
        'component': component, 'mode': mode, 'installationId': 're8ch-agent-' + component,
        'recordName': 'eighti-install-re8ch-agent-' + component,
        'leaseName': 'eighti-lease-re8ch-agent-' + component,
        'inventoryDigest': 'sha256:' + 'a' * 64,
        'resourceUIDs': {'Deployment/example': 'old-resource-uid'}}]}


def assert_no_effect(plan):
    assert not plan['executionAllowed'] and not plan['prune']
    assert not plan['coreInstallationIncluded'] and not plan['installedStateInferred']
    assert plan['inventory'] == plan['permissionRequests'] == []
    for module in plan['modules']:
        assert not module['executionAllowed'] and not module['installable']
        assert module['inventory'] == module['permissionRequests'] == []


def test_confirmed_customer_mapping_and_module_state_are_exact():
    re8ch = resolver.resolve(selection())
    atlantic = resolver.resolve(selection('atlantic'))
    assert {m['component'] for m in re8ch['modules']} == {'litellm', 'agent-town', 'sandbox', 'connectool', 'toolhive'}
    assert [(m['component'], m['mode']) for m in atlantic['modules']] == [('stalwart', 'managed')]
    for plan in [re8ch, atlantic]:
        assert_no_effect(plan)
        assert all(m['status'] == 'not-installable' for m in plan['modules'])
        assert len({m['recordName'] for m in plan['modules']}) == len(plan['modules'])
        assert len({m['leaseName'] for m in plan['modules']}) == len(plan['modules'])


def test_preset_never_silently_adds_dependencies_and_all_disabled_has_no_inventory():
    value = selection(); value['components'].pop()
    with pytest.raises(ValueError, match='every component mode'):
        resolver.resolve(value)
    value = selection()
    for c in value['components']:
        c['mode'] = 'disabled'
    result = resolver.resolve(value)
    assert result['modules'] == []
    assert len(result['requestedComponents']) == 5
    assert_no_effect(result)
    value.pop('preset'); value['components'] = []
    assert resolver.resolve(value)['modules'] == []


@pytest.mark.parametrize('mode', ['disabled', 'external', 'absent'])
def test_unselecting_managed_module_retains_history_and_only_proposes_separate_review(mode):
    value = selection(); row = next(c for c in value['components'] if c['component'] == 'toolhive')
    if mode == 'absent':
        value.pop('preset'); value['components'].remove(row)
    else:
        row['mode'] = mode
        if mode == 'external':
            row['externalRef'] = {'endpoint': 'https://tools.customer.example/mcp', 'authorizationRef': 'credential://customer/tools'}
    before = installed(); original = copy.deepcopy(before)
    plan = resolver.resolve(value, before)
    assert_no_effect(plan)
    assert before == original
    assert plan['retainedRevokeCandidates'] == [{
        'component': 'toolhive', 'installedRecord': original['modules'][0],
        'action': 'review-retained-revoke', 'dataDisposition': 'retain',
        'requiresSeparateApproval': True, 'executionAllowed': False}]


def test_customer_owned_external_tool_is_never_adopted_or_revoked_by_selection():
    value = selection(); row = next(c for c in value['components'] if c['component'] == 'toolhive')
    with pytest.raises(ValueError, match='reviewed adoption'):
        resolver.resolve(value, installed('external'))
    row.update(mode='external', externalRef={'endpoint': 'https://tools.customer.example/mcp', 'authorizationRef': 'anonymous'})
    assert resolver.resolve(value, installed('external'))['retainedRevokeCandidates'] == []
    row.clear(); row.update(component='toolhive', mode='disabled')
    assert resolver.resolve(value, installed('external'))['retainedRevokeCandidates'] == []


@pytest.mark.parametrize('endpoint', ['http://host/mcp', 'https://user:password@host/mcp', 'https://host/mcp?token=private', 'https://host/mcp#fragment', 'https://host:0', 'https://host:99999', 'https://host/\nprivate', 'https://host\\private'])
def test_external_reference_rejects_credential_or_transport_ambiguity(endpoint):
    value = selection('atlantic'); value['components'][0].update(mode='external', externalRef={'endpoint': endpoint, 'authorizationRef': 'anonymous'})
    with pytest.raises(ValueError):
        resolver.resolve(value)


@pytest.mark.parametrize('mutation', ['duplicate', 'unknown', 'unknown-mode', 'injected-inventory', 'injected-recipe', 'managed-with-external', 'raw-credential'])
def test_selection_cannot_manufacture_resource_or_recipe_authority(mutation):
    value = selection('atlantic')
    if mutation == 'duplicate': value['components'].append(copy.deepcopy(value['components'][0]))
    elif mutation == 'unknown': value['components'][0]['component'] = 'core'
    elif mutation == 'unknown-mode': value['components'][0]['mode'] = 'reuse-and-own'
    elif mutation == 'injected-inventory': value['inventory'] = ['foreign-resource']
    elif mutation == 'injected-recipe': value['components'][0]['recipe'] = '/tmp/arbitrary'
    elif mutation == 'managed-with-external': value['components'][0]['externalRef'] = {'endpoint': 'https://host/mcp', 'authorizationRef': 'anonymous'}
    else: value['components'][0].update(mode='external', externalRef={'endpoint': 'https://host/mcp', 'authorizationRef': 'raw-password'})
    with pytest.raises((ValueError, jsonschema.ValidationError)):
        resolver.resolve(value)


@pytest.mark.parametrize('mutation', ['foreign-customer', 'shared-record', 'shared-lease', 'identity-change'])
def test_prior_records_are_customer_and_module_bound(mutation):
    value = selection(); state = installed()
    if mutation == 'foreign-customer': state['customerId'] = 'foreign'
    elif mutation == 'identity-change': state['modules'][0]['recordName'] = 'another-record'
    else:
        second = copy.deepcopy(state['modules'][0]); second['component'] = 'sandbox'; second['installationId'] += '-2'
        if mutation == 'shared-record': second['leaseName'] += '-2'
        else: second['recordName'] += '-2'
        state['modules'].append(second)
    with pytest.raises(ValueError): resolver.resolve(value, state)


def test_actual_build_cli_is_deterministic_private_and_refuses_receipt_overwrite(tmp_path):
    source = BASE / 'customers/atlantic.json'; out = tmp_path / 'plan.json'
    cmd = [sys.executable, str(ROOT / 'operations/modules/selection.py'), str(source), '--output', str(out)]
    subprocess.run(cmd, check=True)
    assert json.loads(out.read_text()) == resolver.resolve(selection('atlantic'))
    assert out.stat().st_mode & 0o777 == 0o600
    assert subprocess.run(cmd, capture_output=True).returncode != 0


def test_catalog_json_cannot_claim_an_unimplemented_recipe_is_qualified(monkeypatch):
    original = resolver._load
    def changed(name):
        value = original(name)
        if name == 'catalog.json':
            value['components'][0]['managedRecipe'] = {'qualified': True, 'inventory': ['foreign']}
        return value
    monkeypatch.setattr(resolver, '_load', changed)
    with pytest.raises(jsonschema.ValidationError):
        resolver.resolve(selection())


def test_external_observation_does_not_require_or_manufacture_product_record():
    value = selection(); value['components'] = []; value.pop('preset')
    state = {'schemaVersion': 1, 'customerId': 're8ch', 'modules': [{'component': 'toolhive', 'mode': 'external'}]}
    plan = resolver.resolve(value, state)
    assert plan['modules'] == plan['retainedRevokeCandidates'] == []
    assert_no_effect(plan)


def test_actual_cli_rejects_private_invalid_input_without_echo(tmp_path):
    value = selection('atlantic')
    private = 'synthetic-private-value-not-for-logs'
    value['components'][0].update(mode='external', externalRef={'endpoint': 'https://host/mcp', 'authorizationRef': private})
    source = tmp_path / 'invalid.json'; source.write_text(json.dumps(value))
    response = subprocess.run([sys.executable, str(ROOT / 'operations/modules/selection.py'), str(source)], capture_output=True, text=True)
    assert response.returncode != 0 and response.stdout == ''
    assert private not in response.stderr and 'private input suppressed' in response.stderr
