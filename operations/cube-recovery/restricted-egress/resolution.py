"""Reduce an applied native response to public, bounded CLI dial metadata."""
import argparse
import hashlib
import ipaddress
import json
import re
from datetime import datetime, timezone
from pathlib import Path

HOST = 'tools.service.re8ch.com'
JMAP_HOST = 'id.re8ch.com'
MODEL_HOST = 'litellm.service.re8ch.com'
MODEL_POLICY_HASH = '1151257d6ab554611f67eec555d4892c9f1907294f978b40a959107d8bffd1ca'
SANDBOX = '1ec5b2aff241444abfa0540eff315be1'
POLICY_HASH = 'dfd42002663580035a950c06cc8798c68941af5083728f3ad7a80aa9af9f4fb6'


def cli_metadata(response, now=None, hostname=HOST, profile="tools-mail"):
    return _metadata(response, SANDBOX, now, hostname, profile)


def _metadata(response, sandbox, now, hostname, profile):
    if profile not in ("tools-mail", "agent-model"): raise ValueError("fixed network profile required")
    policy = MODEL_POLICY_HASH if profile == "agent-model" else POLICY_HASH
    expected_hosts = {HOST, JMAP_HOST, MODEL_HOST} if profile == "agent-model" else {HOST, JMAP_HOST}
    now = now or datetime.now(timezone.utc)
    if (response.get('sandboxID') != sandbox or response.get('networkHandle') != sandbox
            or response.get('policyHash') != policy or response.get('restrictedHTTPS') is not True):
        raise ValueError('exact applied restricted policy required')
    hosts = response.get('resolvedHosts')
    if not isinstance(hosts, dict) or set(hosts) != expected_hosts or hostname not in hosts:
        raise ValueError('exact dual-host resolution required')
    for values in hosts.values():
        if not isinstance(values, list) or not 1 <= len(values) <= 4 or values != sorted(set(values)):
            raise ValueError('canonical bounded resolution required')
        for value in values:
            ip = ipaddress.ip_address(value)
            if ip.version != 4 or not ip.is_global or ip.is_multicast or ip.is_reserved:
                raise ValueError('public IPv4 required')
    if response.get('resolvedPublicIPs') != hosts[HOST]:
        raise ValueError('legacy tools resolution mismatch')
    expiry = response.get('resolutionExpiresAt', '')
    deadline = datetime.fromisoformat(expiry.replace('Z', '+00:00'))
    if deadline.tzinfo is None or not 0 < (deadline - now).total_seconds() <= 120:
        raise ValueError('unexpired native deadline required')
    parts = [HOST, policy, hosts[HOST], JMAP_HOST, hosts[JMAP_HOST]]
    if profile == 'agent-model': parts.extend([MODEL_HOST, hosts[MODEL_HOST]])
    expected = hashlib.sha256(json.dumps(parts, separators=(',', ':')).encode()).hexdigest()
    if not re.fullmatch('[a-f0-9]{64}', response.get('resolutionHash', '')) or response['resolutionHash'] != expected:
        raise ValueError('resolution commitment mismatch')
    return {'hostname': hostname, 'port': 443, 'addresses': hosts[hostname],
            'expiresAt': expiry, 'policyHash': policy, 'resolutionHash': expected}


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--response', type=Path, required=True)
    parser.add_argument('--hostname', choices=(HOST, JMAP_HOST, MODEL_HOST), default=HOST)
    parser.add_argument('--profile', choices=('tools-mail','agent-model'), default='tools-mail')
    args = parser.parse_args()
    print(json.dumps(cli_metadata(json.loads(args.response.read_text()), hostname=args.hostname, profile=args.profile), indent=2))
