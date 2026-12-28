"""Signal a protected delivery scan. No product identifier leaves this worker."""
import hashlib
import os
import re
import time

from owner_edits import _require
import owner_worker as worker

FLOW = '.github/workflows/owner-dispatch.yml'
# This workflow checks github.ref_protected before signing the handoff.
PINS = {
    1427102412: 'd5fb3ae7675f130a7e3646c221379f9d6488d8bc',
    1386797500: '2588fecd573c903a4668cca4200a2f2397df7e60',
    1461281689: '392ed9b44511f7f61f98b5d20347236e710e098f',
}
DEST = '/repos/re8ch/service-backend/issues/6019'
MESSAGE = '8i-delivery-wake-v1'


def fresh(state):
    return type(state.get('consumed_at')) is int and 0 <= time.time() - state['consumed_at'] < 1800


def notify(api, issue, state, oid, agent, deadline, home):
    match = re.fullmatch(r're8ch/id-([1-9][0-9]{0,18})', api.scope)
    if not match:
        return
    rid = int(match[1])
    if (rid not in PINS or not re.fullmatch(r'/repos/re8ch/[a-zA-Z0-9_.-]+', api.root) or agent not in ('zenith', 'solaris')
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

    route = '/actions/runs/' + run
    record = get(route)
    if record['status'] != 'completed' or record['conclusion'] != 'success':
        return
    _require(record['id'] == int(run) and record['run_attempt'] == int(attempt)
             and record['repository']['id'] == record['head_repository']['id'] == rid
             and record['head_sha'] == base and record['head_branch'] == 'main'
             and record['path'] == FLOW
             and record['event'] in ('schedule', 'issues', 'issue_comment', 'push', 'workflow_dispatch'))
    branch = get('/branches/main')
    _require(branch['protected'] is True and branch['commit']['sha'] == base
             and get('/contents/' + FLOW + '?ref=' + base)['sha'] == PINS[rid])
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
    if get(f'/pulls?state=all&head=re8ch:8i/repair-{n}&per_page=1') != []:
        return
    item = get(f'/issues/{n}')
    labels = {x['name'].lower() for x in item['labels']}
    _require(item['state'] == 'open' and 'pull_request' not in item and not item['locked']
             and not item['assignees'] and str(item['id']) == state['approval']
             and item['html_url'] == state['url'] and 'agent:working' in labels
             and not labels.intersection({'8i:ready', '8i:product', 'agent:blocked', 'do not automate'})
             and hashlib.sha256((item['title'] + '\n\n' + (item['body'] or '')).encode()).hexdigest()
             == state['task_sha256'])
    deadline()
    central = worker.connect(worker.WAKE_SCOPE)
    try:
        target = central('GET', DEST, None)
        _require(target['id'] == 7320394400 and target['state'] == 'open' and not target['locked']
                 and 'pull_request' not in target)
        _require(get(f'/git/ref/heads/8i-claims/issue-{n}')['object']['sha'] == oid
                 and get(f'/git/ref/heads/8i/repair-{n}')['object']['sha'] == head)
        latest = get(route)
        _require(all(latest[k] == record[k] for k in ('id', 'run_attempt', 'status', 'conclusion', 'head_sha'))
                 and latest['repository']['id'] == rid)
        deadline()
        _require(fresh(state))
        # Reserve before the only externally visible write, including on timeout.
        marker.touch(mode=0o600, exist_ok=False)
        reply = central('POST', DEST + '/comments', {'body': MESSAGE})
        _require(reply['user']['id'] == 368531144 and reply['user']['login'] == '8i-agent[bot]'
                 and reply['body'] == MESSAGE)
        print('owner-peer delivery wake sent', flush=True)
    finally:
        central('DELETE', '/installation/token', None)
