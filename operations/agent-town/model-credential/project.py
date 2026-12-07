#!/usr/bin/env python3
"""Fixed write-only custody projection; never log credential material or bodies."""
import base64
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

class ProjectionHTTPError(Exception):
    def __init__(self, stage, status, checks=None):
        super().__init__('fixed credential projection HTTP rejection')
        self.stage, self.status, self.checks = stage, status, checks

    def evidence(self):
        value = {'outcome': 'failed', 'reason': str(self), 'stage': self.stage, 'status': self.status}
        if self.checks is not None:
            value['oidcContract'] = self.checks
        return value

def claim_checks(token):
    """Evidence only: Kubernetes remains the signature/authorization authority."""
    expected = {
        'iss': 'https://token.actions.githubusercontent.com',
        'aud': AUDIENCE, 'repository': '8iops/agent-gitops',
        'repository_id': '1435935941', 'repository_owner_id': '334604670',
        'repository_visibility': 'public', 'ref': 'refs/heads/main',
        'workflow_ref': WORKFLOW, 'runner_environment': 'github-hosted',
        'environment': 're8ch-agent-town',
        'sub': 'repo:8iops@334604670/agent-gitops@1435935941:environment:re8ch-agent-town',
        'event_name': 'workflow_dispatch',
    }
    try:
        segment = token.split('.')[1]
        claims = json.loads(base64.urlsafe_b64decode(segment + '=' * (-len(segment) % 4)))
        if not isinstance(claims, dict):
            raise ValueError()
        return {key: claims.get(key) == value for key, value in expected.items()}
    except (IndexError, ValueError, TypeError):
        return {'payloadDecoded': False}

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
    context = ssl.create_default_context(cadata=ca) if ca.strip() else ssl.create_default_context()
    request_url = environ['ACTIONS_ID_TOKEN_REQUEST_URL']
    if not request_url.startswith('https://'):
        raise ValueError('OIDC endpoint rejected')
    request_url += ('&' if '?' in request_url else '?') + urlencode({'audience': AUDIENCE})
    request = Request(request_url, headers={'Authorization': 'bearer ' + environ['ACTIONS_ID_TOKEN_REQUEST_TOKEN']})
    try:
        with opener(request, timeout=20) as response:
            payload = response.read(32769)
    except HTTPError as error:
        raise ProjectionHTTPError('github-oidc', error.code) from None
    if len(payload) > 32768:
        raise ValueError('OIDC response rejected')
    token = json.loads(payload)['value']
    if not isinstance(token, str) or not token or len(token) > 16384:
        raise ValueError('OIDC response rejected')
    checks = claim_checks(token)
    body = json.dumps({'stringData': {'api-key': key}}, separators=(',', ':')).encode()
    request = Request(TARGET, data=body, method='PATCH', headers={
        'Authorization': 'Bearer ' + token,
        'Content-Type': 'application/merge-patch+json',
    })
    try:
        with opener(request, timeout=20, context=context) as response:
            if response.status != 200:
                raise ValueError('fixed credential projection rejected')
            # The response may contain Secret data. Never read, print or persist it.
    except HTTPError as error:
        raise ProjectionHTTPError('kubernetes-secret-patch', error.code, checks) from None
    return {'outcome': 'projected', 'target': 'agent-town-codex-aurora', 'credentialField': 'api-key'}

def main():
    try:
        result = project()
    except ProjectionHTTPError as error:
        print(json.dumps(error.evidence()), file=sys.stderr)
        return 1
    except (URLError, OSError, ValueError, KeyError, TypeError):
        print(json.dumps({'outcome': 'failed', 'reason': 'fixed credential projection unavailable'}), file=sys.stderr)
        return 1
    print(json.dumps(result, separators=(',', ':')))
    return 0

if __name__ == '__main__':
    raise SystemExit(main())
