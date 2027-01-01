"""Submit a verified repair to the local GitHub App broker."""
import hashlib
from product.github_apps.owner_links import session_branch, branch_param
import os
from product.github_apps import owner_identity as worker_identity
import re
import time

from owner_edits import _require
import http.client
import json

FLOW = '.github/workflows/owner-dispatch.yml'
# This workflow checks github.ref_protected before signing the handoff.
# Trust reviewed workflow templates, binding the repository guard at runtime.
TEMPLATES = frozenset({
    # product/github_apps/templates/owner-dispatch-default.yml.in
    '40d0a3b87837d47738d7f6d1c1fb0fd6a48402a9422d49588a20361747023a07',
    '52f1158042c0c96e43c53f3a0df927c64f2fe735c6be8093ed213bb0854547a1',
    'e398e12d46455c7153166871dc98a60fc292810d2d64497b2d1c72f99b229b2d',
    'e5e57f574d2f9e1f5c3af9272d690cfcb802c5e2026b04d443838052c64f8b1d',
    # product/github_apps/templates/owner-dispatch.yml.in
    '4848aac342e7b21b0c6bf838fbba2c1097113977a3d9a747254835c083ac88cb',
    'ac220039172baa44719f5d1de386d3517f35b902561813b90471b4fb5d3e3171',
    'acfcc2e686c8edce5fde3f946ee543c3194fe67d81fd3488587dbacab6cd15bf',
    '1c9934fead6502ccc0d054aa469101285a15b3b1feff9f410ec7365f0ce6549a',
    '94f80d572299895803a0238dc843a8b6d27e910c85cb7d558b7f9f7a3a178a17',
    '75d37a9dba7045e4bbe5e54811c8837072b7552db359d399b15675e93270877d',
    '20e4f6423cc6e0894d0d290b7354f71529c52780e1dc529a893ad49537a69926',
    'cc2b68f2d8f831cf7488197c7e0820c6d840d88d57ede1a1459dd04e1066f990',
    '415215ef9245ec1d6afba0bcd214224cea1a6fc1c38d57edf1403f6bbbcc799e',
    'c6683f197fcff9ec8eefc4e54fe49af66f9efc80ce49e0f03683c8a7ce3751b9',
    'c5e295d31278e5b88a8fe93b9f4e752f65586727396efe6d8ed0d3f3ce1dec6a',
    '4abbef1a6278d8856d1ff0bd6e92ff623e63b0d9bdb7a059b80dd1d8ea611416',
    '7e7760182c9f95e0cf58af571901910c8fe1b61a819f359e48722da249160da3',
    'ce0193bd8fe6b71eb2f42f03cd66a747a5fbca930aa501f084d552b52ec4792f',
    'a4813c2eeb31aafe2d66afe9b53d13ec9a2bf64f1a0c46f7ee7685f036ef1f90',
    'ebdca1fa3adc06c07abaea1264b2004a291584562b17338ef628cf2e264d9e1e',
    '29a5de530976f737544db4e2542162e72888c64441d322e7ae7e02790f112805',
    '3b4348bf7819ccccfd1caf2a570b9a50ab5aeb63784c044de3dcec53523f416e',
    '5d145e3ebf1a7d4e0016c89bff70a82abf06d9eda7fe76f264cdda6a2c49c6c1',
    'b2ad6398a4df8024b831f69514c1aac2fbf9e79f275830b1224897c5876853b9',
})


def workflow_pin(repository, rid, get, default='main'):
    import base64
    _require(re.fullmatch(r'[A-Za-z0-9-]+/[A-Za-z0-9_.-]+', repository) and type(rid) is int and rid > 0)
    row = get('/contents/' + FLOW + '?ref=' + branch_param(default))
    raw = base64.b64decode(''.join(row['content'].split()), validate=True)
    guard = f"github.repository == '{repository}'".encode()
    _require(raw.count(guard) == 1 and hashlib.sha256(
        raw.replace(guard, b"github.repository == '@repository@'")).hexdigest() in TEMPLATES)
    blob = hashlib.sha1(b'blob %d\0' % len(raw) + raw).hexdigest()
    _require(row['sha'] == blob)
    return blob


def fresh(state):
    return type(state.get('consumed_at')) is int and 0 <= time.time() - state['consumed_at'] < 1800


def notify(api, issue, state, oid, agent, deadline, home):
    match = re.fullmatch(r'[A-Za-z0-9-]+/id-([1-9][0-9]{0,18})', api.scope)
    if not match:
        return
    rid = int(match[1])
    from owner_edits import PRODUCTS
    owner = api.scope.split('/')[0]
    if (api.scope not in PRODUCTS or not re.fullmatch(r'/repos/' + re.escape(owner) + r'/[a-zA-Z0-9_.-]+', api.root) or agent not in worker_identity.WORKERS
            or agent != state.get('agent') or os.getenv('AGENT_TOWN_AGENT_REF') != 'centurion-' + agent
            or not fresh(state)):
        return
    n = issue['number']
    _require(type(n) is int and 0 < n < 2**31 and state['issue'] == n
             and state['multi'] is True and state['state'] == 'unconfirmed' and 'receipt' not in state
             and state['url'] == issue['html_url'] == f'https://github.com/{api.root[7:]}/issues/{n}'
             and re.fullmatch('[a-f0-9]{40}', oid) and re.fullmatch('[a-f0-9]{64}', state['consumed'])
             and re.fullmatch('[a-f0-9]{32}', state['fence']))
    handoff = state['handoff']
    head, digest, attempt = handoff['head'], handoff['digest'], handoff['attempt']
    run, base = state['run'], state['revision']
    _require(set(handoff) == {'head', 'digest', 'attempt'}
             and re.fullmatch('[a-f0-9]{40}', base) and re.fullmatch('[a-f0-9]{40}', head)
             and re.fullmatch('[a-f0-9]{64}', digest)
             and re.fullmatch('[1-9][0-9]{0,19}', run) and re.fullmatch('[1-9][0-9]{0,8}', attempt))
    marker = home / f'.delivery-wake-{rid}-{run}-{attempt}'
    if marker.exists():
        return

    def get(path):
        return api('GET', api.root + path, None)

    default = session_branch(api)
    route = '/actions/runs/' + run
    record = get(route)
    if record['status'] != 'completed' or record['conclusion'] != 'success':
        return
    _require(record['id'] == int(run) and record['run_attempt'] == int(attempt)
             and record['repository']['id'] == record['head_repository']['id'] == rid
             and record['head_sha'] == base and record['head_branch'] == default
             and record['path'] == FLOW
             and record['event'] in ('schedule', 'issues', 'issue_comment', 'push', 'workflow_dispatch'))
    branch = get('/branches/' + branch_param(default))
    _require(branch['protected'] is True and branch['commit']['sha'] == base
             and get('/contents/' + FLOW + '?ref=' + base)['sha'] == workflow_pin(api.root[7:], rid, get, default))
    jobs = get(route + '/attempts/' + attempt + '/jobs?per_page=100')
    _require(len(jobs['jobs']) == jobs['total_count'])
    marks = [job for job in jobs['jobs'] if job['name'].startswith('8i-receipt-v1 ')]
    expected = f"8i-receipt-v1 {n} {head} {digest} {state['fence']}"
    _require(len(marks) == 1 and marks[0]['name'] == expected and marks[0]['conclusion'] == 'success'
             and marks[0]['run_id'] == int(run) and marks[0]['run_attempt'] == int(attempt))
    signed = get('/commits/' + head)
    _require(signed['sha'] == head and signed['author']['id'] == 41898282
             and signed['author']['login'] == 'github-actions[bot]'
             and signed['commit']['verification']['verified'] is True
             and signed['commit']['message'].strip() == f'8i {agent} repair for #{n}\n\nReviewed patch SHA256 {digest}'
             and [p['sha'] for p in signed['parents']] == [base])
    if get(f'/pulls?state=all&head={owner}:8i/repair-{n}&per_page=1') != []:
        return
    item = get(f'/issues/{n}')
    labels = {x['name'].lower() for x in item['labels']}
    _require(item['state'] == 'open' and 'pull_request' not in item and not item['locked']
             and not item['assignees'] and str(item['id']) == state['approval']
             and item['html_url'] == state['url'] and 'agent:working' in labels
             and not labels.intersection({'agent:blocked', 'do not automate'})
             and hashlib.sha256((item['title'] + '\n\n' + (item['body'] or '')).encode()).hexdigest()
             == state['task_sha256'])
    deadline()
    _require(get(f'/git/ref/heads/8i-claims/issue-{n}')['object']['sha'] == oid
             and get(f'/git/ref/heads/8i/repair-{n}')['object']['sha'] == head)
    latest = get(route)
    _require(all(latest[k] == record[k] for k in ('id', 'run_attempt', 'status', 'conclusion', 'head_sha'))
             and latest['repository']['id'] == rid)
    deadline()
    _require(fresh(state))
    # Reserve before the only externally visible write, including on timeout.
    marker.touch(mode=0o600, exist_ok=False)
    reply = submit(api.scope, n)
    _require(reply['actor'] == agent + '-of-8i[bot]' and type(reply['number']) is int and reply['number'] > 0)


def submit(scope, issue):
    conn = http.client.HTTPConnection('127.0.0.1', 8768, timeout=110)
    try:
        conn.request('POST', '/draft', json.dumps(dict(repository=scope, issue=issue)), {'X-Centurion': 'github'})
        response = conn.getresponse()
        _require(response.status == 200)
        return json.load(response)
    finally:
        conn.close()
