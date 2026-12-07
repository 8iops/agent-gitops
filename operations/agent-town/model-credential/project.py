#!/usr/bin/env python3
"""Fixed write-only custody projection; never log credential material or bodies."""
import json
import os
import ssl
import sys
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, HTTPRedirectHandler, HTTPSHandler, build_opener

AUDIENCE = 'https://kube-api.re8ch.com/release-executor-agent-runtime'
TARGET = 'https://kube-api.service.re8ch.com/api/v1/namespaces/tenant-infrastructure/secrets/agent-town-codex-aurora'
WORKFLOW = '8iops/agent-gitops/.github/workflows/agent-town-codex-model-credential.yml@refs/heads/main'

class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, request, response, code, message, headers, new_url):
        raise HTTPError(request.full_url, code, 'redirect rejected', {}, None)

def secure_open(request, *, timeout, context=None):
    handlers = [NoRedirect()]
    if context is not None:
        handlers.append(HTTPSHandler(context=context))
    return build_opener(*handlers).open(request, timeout=timeout)

def project(environ=os.environ, opener=secure_open):
    if environ.get('GITHUB_REF') != 'refs/heads/main' or environ.get('GITHUB_WORKFLOW_REF') != WORKFLOW:
        raise ValueError('exact main workflow required')
    key = environ.get('AGENT_TOWN_COLLEAGUE_API_KEY', '')
    if not key.startswith('sk-') or not 20 <= len(key) <= 512 or any(c.isspace() for c in key):
        raise ValueError('colleague credential contract rejected')
    ca = environ.get('KUBE_API_CA_PEM', '')
    if not ca.strip():
        raise ValueError('cluster CA unavailable')
    context = ssl.create_default_context(cadata=ca)
    request_url = environ['ACTIONS_ID_TOKEN_REQUEST_URL']
    if not request_url.startswith('https://'):
        raise ValueError('OIDC endpoint rejected')
    request_url += ('&' if '?' in request_url else '?') + urlencode({'audience': AUDIENCE})
    request = Request(request_url, headers={'Authorization': 'bearer ' + environ['ACTIONS_ID_TOKEN_REQUEST_TOKEN']})
    with opener(request, timeout=20) as response:
        payload = response.read(32769)
    if len(payload) > 32768:
        raise ValueError('OIDC response rejected')
    token = json.loads(payload)['value']
    if not isinstance(token, str) or not token or len(token) > 16384:
        raise ValueError('OIDC response rejected')
    body = json.dumps({'stringData': {'api-key': key}}, separators=(',', ':')).encode()
    request = Request(TARGET, data=body, method='PATCH', headers={
        'Authorization': 'Bearer ' + token,
        'Content-Type': 'application/merge-patch+json',
    })
    with opener(request, timeout=20, context=context) as response:
        if response.status != 200:
            raise ValueError('fixed credential projection rejected')
        # The response may contain Secret data. Never read, print or persist it.
    return {'outcome': 'projected', 'target': 'agent-town-codex-aurora', 'credentialField': 'api-key'}

def main():
    try:
        result = project()
    except HTTPError as error:
        print(json.dumps({'outcome': 'failed', 'reason': 'credential projection HTTP rejection', 'status': error.code}), file=sys.stderr)
        return 1
    except (URLError, OSError, ValueError, KeyError, TypeError):
        print(json.dumps({'outcome': 'failed', 'reason': 'fixed credential projection unavailable'}), file=sys.stderr)
        return 1
    print(json.dumps(result, separators=(',', ':')))
    return 0

if __name__ == '__main__':
    raise SystemExit(main())
