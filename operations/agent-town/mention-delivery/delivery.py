"""One trusted installation, one approved assignment, one Agent channel."""
import argparse
import datetime as dt
import hashlib
import http.client
import json
import os
from pathlib import Path
import re
import socket
import stat
import urllib.request
import uuid

ROOT = Path('/run/8i-mention')
READER = Path('/run/8i-github/github-installation.sock')
REPO = '8iops/agent-gitops'
ISSUE = f'https://github.com/{REPO}/issues/999'
API = f'/repos/{REPO}/issues/comments/'
REST = 'https://db-rw.re8ch.com/identity/rest/v1/rpc/'
ROLES = {'courier': 6221064, 'host': 6221069, 'scout': 6221075}


def require(condition):
    if not condition:
        raise ValueError('mention delivery denied')


def stamp(value):
    t = dt.datetime.fromisoformat(value.replace('Z', '+00:00'))
    require(t.tzinfo is not None)
    return t


def sha(data):
    return hashlib.sha256(data.encode()).hexdigest()


def approval():
    info = ROOT.lstat()
    require(info.st_uid == os.geteuid() and info.st_mode == stat.S_IFDIR | 0o700)
    with os.fdopen(os.open(ROOT / 'assignment.json', os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), 'rb') as f:
        info = os.fstat(f.fileno())
        require(info.st_uid == os.geteuid() and info.st_mode == stat.S_IFREG | 0o600 and
                info.st_nlink == 1 and info.st_size <= 4096)
        return json.load(f)


def fetch(comment):
    require(type(comment) is int and 0 < comment < 2**63)
    info = READER.lstat()
    require(info.st_uid == os.geteuid() and info.st_mode == stat.S_IFSOCK | 0o600)
    with socket.socket(socket.AF_UNIX) as sock:
        sock.settimeout(12)
        sock.connect(str(READER))
        sock.sendall(f'GET {API}{comment} HTTP/1.1\r\nHost: installation\r\nConnection: close\r\n\r\n'.encode())
        with http.client.HTTPResponse(sock) as response:
            response.begin()
            require(response.status == 200)
            body = response.read(1048577)
            require(len(body) <= 1048576)
            return json.loads(body)


def task(policy, observed, now):
    b = policy['binding']
    role = b['agentRef'].removeprefix('town-test-')
    require(role in ROLES and b['agentRef'] == 'town-test-' + role and
            b['appId'] == ROLES[role] and b['installationId'] > 0 and b == observed['binding'])
    for value in (b['userId'], b['runtimeUID'], policy['authorizationId']):
        require(str(uuid.UUID(value)) == value)
    require(re.fullmatch('[a-f0-9]{32}', policy['providerSandboxId']))
    item = observed['resource']
    comment = policy['commentId']
    url = f'{ISSUE}#issuecomment-{comment}'
    require(type(comment) is int and 0 < comment < 2**63 and item['id'] == comment and
            item['html_url'] == url and item['issue_url'] == 'https://api.github.com/repos/' + REPO + '/issues/999')
    require(stamp(policy['issuedAt']) <= now < stamp(policy['expiresAt']))
    require(sha(item['body']) == policy['bodySHA256'] and
            f'@{role}-of-8i[bot]' in item['body'].split())
    # The owner assignment and enterprise Issue have separate identities.
    # A replay cannot manufacture another task by changing the permit or time.
    ref = 'mention-' + sha(b['agentRef'] + '\n' + url)
    return dict(p_channel_ref=b['agentRef'], p_task_ref=ref, p_event_id=ref,
                p_source_kind='manual', p_source_repo=REPO, p_source_number=None,
                p_source_url=url, p_title='Review the assigned GitHub comment',
                p_summary='Read the exact assignment through your own GitHub App. '
                          'Use only authorized tools. Assignment SHA256 ' + policy['bodySHA256'],
                p_priority='normal', p_labels=['executor:managed-cube'],
                p_source_updated_at=policy['issuedAt'])


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        raise ValueError('no RPC redirects')


def rpc(name, data):
    req = urllib.request.Request(REST + name, data=json.dumps(data).encode(),
                                 headers={'Authorization': 'Bearer ' + os.environ['IDENTITY_SERVICE_KEY'],
                                          'Content-Type': 'application/json'})
    with urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect()).open(req, timeout=12) as response:
        require(response.status == 200)
        return json.loads(response.read(1 << 20))


def deliver(policy, observed, apply, now):
    job = task(policy, observed, now)
    result = {'agent': job['p_channel_ref'], 'task': job['p_task_ref'], 'published': False}
    if not apply:
        return result
    b = policy['binding']
    scope = dict(p_id=policy['authorizationId'], p_subject=b['userId'], p_runtime=b['runtimeUID'],
                 p_sandbox=policy['providerSandboxId'], p_tenant='re8ch')
    channel = dict(p_agent_ref=b['agentRef'], p_channel_ref=b['agentRef'])
    # The channel and the public identity must be provisioned by the owner.
    require(isinstance(rpc('agent_bulletin_for_agent', channel), list))
    permit = rpc('tenant_agent_session_permit', scope)
    require(permit and permit['purpose'] == 'tenant-agent' and permit['organizationRef'] == 're8ch'
            and permit['authorizationId'] == scope['p_id'] and permit['userId'] == scope['p_subject']
            and permit['runtimeUID'] == scope['p_runtime'] and permit['providerSandboxId'] == scope['p_sandbox'])
    require(approval() == policy and dt.datetime.now(dt.timezone.utc) + dt.timedelta(seconds=15)
            < min(stamp(policy['expiresAt']), stamp(permit['expiresAt']), stamp(permit['standingGrantUntil'])))
    receipt = rpc('publish_agent_channel_task', job)
    require(receipt['taskRef'] == job['p_task_ref'] and
            stamp(receipt['sourceUpdatedAt']) == stamp(job['p_source_updated_at']))
    result.update(published=True, state=receipt['state'])
    return result


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--apply', action='store_true')
    args = parser.parse_args()
    try:
        plan = approval()
        print(json.dumps(deliver(plan, fetch(plan['commentId']), args.apply, dt.datetime.now(dt.timezone.utc))))
    except Exception:
        raise SystemExit('approved assignment unavailable; inspect provider status before retrying')
