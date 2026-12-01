import hashlib
import json
from datetime import datetime, timedelta, timezone
import pytest
from resolution import cli_metadata, HOST, SANDBOX, POLICY_HASH


def fixture():
    now = datetime(2026, 12, 1, tzinfo=timezone.utc)
    ips = ['1.1.1.1']
    response = {'sandboxID': SANDBOX, 'networkHandle': SANDBOX, 'policyHash': POLICY_HASH,
                'restrictedHTTPS': True, 'resolvedPublicIPs': ips,
                'resolutionExpiresAt': (now + timedelta(seconds=100)).isoformat(),
                'resolutionHash': hashlib.sha256(json.dumps([HOST, POLICY_HASH, ips], separators=(',', ':')).encode()).hexdigest()}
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
