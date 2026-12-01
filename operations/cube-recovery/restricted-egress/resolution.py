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
SANDBOX = '1ec5b2aff241444abfa0540eff315be1'
POLICY_HASH = 'dfd42002663580035a950c06cc8798c68941af5083728f3ad7a80aa9af9f4fb6'


def cli_metadata(response, now=None, hostname=HOST):
    now = now or datetime.now(timezone.utc)
    if (response.get('sandboxID') != SANDBOX or response.get('networkHandle') != SANDBOX
            or response.get('policyHash') != POLICY_HASH or response.get('restrictedHTTPS') is not True):
        raise ValueError('exact applied restricted Aurora policy required')
    hosts = response.get('resolvedHosts')
    if not isinstance(hosts, dict) or set(hosts) != {HOST, JMAP_HOST} or hostname not in hosts:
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
    expected = hashlib.sha256(json.dumps([HOST, POLICY_HASH, hosts[HOST], JMAP_HOST, hosts[JMAP_HOST]], separators=(',', ':')).encode()).hexdigest()
    if not re.fullmatch('[a-f0-9]{64}', response.get('resolutionHash', '')) or response['resolutionHash'] != expected:
        raise ValueError('resolution commitment mismatch')
    return {'hostname': hostname, 'port': 443, 'addresses': hosts[hostname],
            'expiresAt': expiry, 'policyHash': POLICY_HASH, 'resolutionHash': expected}


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--response', type=Path, required=True)
    parser.add_argument('--hostname', choices=(HOST, JMAP_HOST), default=HOST)
    args = parser.parse_args()
    print(json.dumps(cli_metadata(json.loads(args.response.read_text()), hostname=args.hostname), indent=2))
