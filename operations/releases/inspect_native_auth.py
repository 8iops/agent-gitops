"""Read fixed native ToolHive auth diagnostics; emit no raw logs or credentials."""
import argparse
import json
from pathlib import Path
import re
import subprocess

NAMESPACE = 'toolhive-system'
CATEGORIES = {
    'audience': r'audien|\baud\b',
    'issuer': r'issuer|\biss\b',
    'expired': r'expired|expiration',
    'token_format': r'number of segments|malformed|opaque|parse.*token|token.*parse',
    'signature': r'signature|signing key|jwks',
    'introspection': r'introspect',
    'missing_token': r'missing.*(token|authorization)|no.*bearer',
}


def classify_auth_failures(raw):
    counts = {key: 0 for key in CATEGORIES}
    other = 0
    denied = {'http_request': 0, 'sse_connection': 0, 'other': 0}
    for line in raw.splitlines():
        try:
            event = json.loads(line)
            if event.get('level') == 'AUDIT' and event.get('outcome') == 'denied':
                kind = event.get('type')
                denied[kind if kind in denied else 'other'] += 1
        except (ValueError, AttributeError):
            pass
        lowered = line.lower()
        if not re.search(r'error|failed|invalid|unauthoriz|reject|mismatch|denied', lowered):
            continue
        found = [key for key, pattern in CATEGORIES.items() if re.search(pattern, lowered)]
        for key in found:
            counts[key] += 1
        if not found and re.search(r'auth|token|oidc|jwt', lowered):
            other += 1
    return {'categories': counts, 'otherAuthFailures': other, 'deniedAuditEvents': denied}


def read(args):
    result = subprocess.run(['kubectl', '--request-timeout=20s', *args, '-n', NAMESPACE], capture_output=True, text=True, timeout=30)
    if result.returncode == 0:
        return True, result.stdout, 'read'
    error = result.stderr.lower()
    status = 'forbidden' if 'forbidden' in error else ('not_found' if 'notfound' in error or 'not found' in error else 'read_failed')
    return False, '', status


def inspect():
    summary = {'credentialMaterialReturned': False, 'rawLogsReturned': False}
    allowed, raw, status = read(['get', 'mcpoidcconfig', 're8ch-native-issuer', '-o', 'json'])
    summary['issuerReadAllowed'] = allowed
    summary['issuerReadStatus'] = status
    if allowed:
        inline = json.loads(raw).get('spec', {}).get('inline', {})
        summary['configuredIssuer'] = inline.get('issuer')
        summary['configuredAudience'] = inline.get('clientId')
    allowed, raw, status = read(['logs', 'deployment/re8ch-native', '--tail=300', '--limit-bytes=262144', '--since=1h', '--all-containers=true'])
    summary['logReadAllowed'] = allowed
    summary['logReadStatus'] = status
    if allowed:
        summary.update(classify_auth_failures(raw))
    else:
        summary['diagnosis'] = 'inconclusive: native auth log read ' + status
    return summary


def transport():
    result = {}
    for kind, name in [('httproute', 'catalog-native-probe'), ('virtualmcpserver', 're8ch-native'),
                       ('mcpserver', 're8ch-catalog-runtime-backend')]:
        ok, raw, status = read(['get', kind, name, '-o', 'json'])
        result[kind] = {'read': status}
        if not ok:
            continue
        obj = json.loads(raw)
        observed = obj.get('status') or {}
        conditions = list(observed.get('conditions') or [])
        for parent in observed.get('parents') or []:
            conditions.extend(parent.get('conditions') or [])
        result[kind]['conditions'] = [
            {k: c[k] for k in ('type', 'status', 'reason', 'observedGeneration') if k in c}
            for c in conditions]
        result[kind]['generation'] = obj['metadata'].get('generation')
        if kind == 'virtualmcpserver':
            result[kind]['audience'] = obj['spec']['incomingAuth']['oidcConfigRef'].get('audience')
            result[kind]['serviceMatches'] = 'vmcp-re8ch-native' in (observed.get('url') or '')
    request = {'jsonrpc': '2.0', 'id': 1, 'method': 'initialize',
               'params': {'protocolVersion': '2025-03-26', 'capabilities': {},
                          'clientInfo': {'name': 'native-hotcheck', 'version': '1'}}}
    reply = subprocess.run(['curl', '-q', '--max-time', '15', '--silent', '--output', '/dev/null',
                            '--write-out', '%{http_code}', '-H', 'Content-Type: application/json',
                            '-H', 'Accept: application/json, text/event-stream', '--data', json.dumps(request),
                            'https://tools.service.re8ch.com/tenant-native/toolhive-canary/mcp'],
                           capture_output=True, text=True, timeout=20)
    result['anonymousInitialize'] = {'curlExit': reply.returncode, 'http': reply.stdout.strip()}
    return result


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    args.output.write_text(json.dumps(dict(inspect(), transport=transport()), sort_keys=True) + '\n')
