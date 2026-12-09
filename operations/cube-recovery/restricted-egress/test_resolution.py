import hashlib
import json
from datetime import datetime, timedelta, timezone
import pytest
from resolution import cli_metadata, HOST, JMAP_HOST, SANDBOX, POLICY_HASH


def fixture():
    now = datetime(2026, 12, 1, tzinfo=timezone.utc)
    ips = ['1.1.1.1']
    response = {'sandboxID': SANDBOX, 'networkHandle': SANDBOX, 'policyHash': POLICY_HASH,
                'restrictedHTTPS': True, 'resolvedPublicIPs': ips,
                'resolvedHosts': {HOST: ips, JMAP_HOST: ['8.8.8.8']},
                'resolutionExpiresAt': (now + timedelta(seconds=100)).isoformat(),
                'resolutionHash': hashlib.sha256(json.dumps([HOST, POLICY_HASH, ips, JMAP_HOST, ['8.8.8.8']], separators=(',', ':')).encode()).hexdigest()}
    return now, response


def test_exact_native_metadata_retains_deadline_and_identity():
    now, response = fixture()
    result = cli_metadata(response, now)
    assert result['expiresAt'] == response['resolutionExpiresAt']
    assert result['hostname'] == HOST and result['port'] == 443
    assert result['addresses'] == ['1.1.1.1']


@pytest.mark.parametrize('field,value', [('sandboxID', 'other'), ('restrictedHTTPS', False),
    ('policyHash', '0' * 64), ('resolutionHash', '0' * 64),
    ('resolvedPublicIPs', ['10.43.65.40']), ('resolvedPublicIPs', ['127.0.0.1']),
    ('resolvedPublicIPs', ['169.254.169.254']), ('resolvedPublicIPs', ['224.0.0.1']),
    ('resolvedPublicIPs', ['1.1.1.1', '1.1.1.1']), ('resolvedPublicIPs', [])])
def test_rejects_wrong_authority_or_nonpublic_metadata(field, value):
    now, response = fixture()
    response[field] = value
    with pytest.raises(ValueError): cli_metadata(response, now)


@pytest.mark.parametrize('seconds', [-1, 0, 121])
def test_rejects_expired_or_extended_native_deadline(seconds):
    now, response = fixture()
    response['resolutionExpiresAt'] = (now + timedelta(seconds=seconds)).isoformat()
    with pytest.raises(ValueError): cli_metadata(response, now)


def test_jmap_selector_preserves_exact_host_and_expiry():
    now, response = fixture()
    result = cli_metadata(response, now, JMAP_HOST)
    assert result['hostname'] == JMAP_HOST and result['port'] == 443
    assert result['addresses'] == ['8.8.8.8'] and result['expiresAt'] == response['resolutionExpiresAt']


@pytest.mark.parametrize('hosts', [{HOST: ['1.1.1.1']}, {HOST: ['1.1.1.1'], JMAP_HOST: ['10.0.0.1']},
    {HOST: ['1.1.1.1'], JMAP_HOST: ['8.8.8.8'], 'example.com': ['9.9.9.9']},
    {HOST: ['1.1.1.1'], JMAP_HOST: ['8.8.8.8', '8.8.8.8']}])
def test_invalid_or_expanded_jmap_mapping_rejected(hosts):
    now, response = fixture()
    response['resolvedHosts'] = hosts
    with pytest.raises(ValueError): cli_metadata(response, now)


def test_wrong_jmap_hash_or_hostname_cannot_reuse_tools_resolution():
    now, response = fixture()
    response['resolvedHosts'][JMAP_HOST] = ['9.9.9.9']
    with pytest.raises(ValueError): cli_metadata(response, now, JMAP_HOST)
    now, response = fixture()
    with pytest.raises(ValueError): cli_metadata(response, now, 'mail.re8ch.com')


def test_policy_hash_matches_exact_ordered_native_contract():
    from pathlib import Path
    policy = json.loads(Path(__file__).with_name('policy.json').read_text())
    for rule in policy['rules']:
        rule['match'] = {key: rule['match'][key] for key in ('port','sni','host','method','path','scheme') if key in rule['match']}
    assert hashlib.sha256(json.dumps(policy, separators=(',', ':')).encode()).hexdigest() == POLICY_HASH
    assert policy['allowInternetAccess'] is False and len(policy['rules']) == 3
    assert [(r['match']['sni'], r['match']['port']) for r in policy['rules'][:-1]] == [(HOST,443),(JMAP_HOST,443)]
    assert policy['rules'][-1]['match'] == {} and policy['rules'][-1]['action']['allow'] is False


def test_selected_model_profile_binds_all_three_hosts_and_native_expiry():
    from resolution import MODEL_HOST, MODEL_POLICY_HASH
    now, response = fixture()
    response['policyHash'] = MODEL_POLICY_HASH
    response['resolvedHosts'][MODEL_HOST] = ['9.9.9.9']
    response['resolutionHash'] = hashlib.sha256(json.dumps([HOST, MODEL_POLICY_HASH, ['1.1.1.1'], JMAP_HOST, ['8.8.8.8'], MODEL_HOST, ['9.9.9.9']], separators=(',', ':')).encode()).hexdigest()
    result = cli_metadata(response, now, MODEL_HOST, profile='agent-model')
    assert result['hostname'] == MODEL_HOST and result['addresses'] == ['9.9.9.9']
    assert result['expiresAt'] == response['resolutionExpiresAt']
    response['resolvedHosts'][MODEL_HOST] = ['10.0.0.1']
    with pytest.raises(ValueError): cli_metadata(response, now, MODEL_HOST, profile='agent-model')


def test_selected_model_policy_has_exact_native_hash_and_no_bypass():
    from pathlib import Path
    from resolution import MODEL_HOST, MODEL_POLICY_HASH
    policy=json.loads(Path(__file__).with_name('model-policy.json').read_text())
    for rule in policy['rules']:
        rule['match'] = {key: rule['match'][key] for key in ('port','sni','host','method','path','scheme') if key in rule['match']}
    assert hashlib.sha256(json.dumps(policy,separators=(',', ':')).encode()).hexdigest()==MODEL_POLICY_HASH
    assert policy['allowInternetAccess'] is False and not policy.get('allowOut')
    assert [(r['match']['sni'],r['match']['port']) for r in policy['rules'][:-1]]==[(HOST,443),(JMAP_HOST,443),(MODEL_HOST,443)]
    assert policy['rules'][-1]['action']=={'allow':False,'audit':'none'}
