"""Reconcile quiet, reviewed leaf repairs. Never check out or execute PR code."""
import base64
import os
import re
import time

from . import owner_queue as q, owner_identity as identity, owner_reconcile
from .installer import github_api

MOBILE = 're8ch/mobile-device-remote-operations'
PRODUCTS = {
    MOBILE: (1482162258, {'test', 'image'}),
    're8ch/user-hub': (1386797500, {'build', 'dependency-review', 'security-compliance',
                                   'Analyze (actions)', 'Analyze (javascript-typescript)', 'Analyze (python)', 'CodeQL'}),
    're8ch/comfy-cloud': (1427102412, {'test'}),
    're8ch/Emprico': (1461281689, {'validate', 'entry / context', 'Analyze (python)', 'Analyze (actions)', 'CodeQL'}),
}
HOLD = re.compile(r'\[[ xX]\]|\b(epic|roadmap|milestone|umbrella|partial|phase|hold|follow.up|'
                  r'do not (merge|close)|keep open|manual approval|out of scope|billing|credential|'
                  r'password|authorization|security|migration|payment|deployment)\b|任务池|暂不|分阶段|勿合并', re.I)


HARDWARE = re.compile(
    r'\b(?:physical devices?|real devices?|on[- ]device|POCO|hardware|handset|ADB|manual verification)\b'
    r'|真机|实机|设备验收|手动验证', re.I)


def green(repo, data, head):
    checks = data['check_runs']
    if len(checks) != data['total_count']:
        return False
    passed = set()
    for row in checks:
        name = row['name']
        if row['head_sha'] != head or row['status'] != 'completed':
            return False
        if (repo == MOBILE and name == 'publish-image' and row['conclusion'] == 'skipped'
                and row['app']['id'] == 15368):
            continue
        if row['conclusion'] == 'skipped' and repo != MOBILE and name in {'publish', 'report-production', 'entry'}:
            continue
        if row['conclusion'] != 'success':
            return False
        if row['app']['id'] == (57789 if name == 'CodeQL' else 15368):
            passed.add(name)
    return PRODUCTS[repo][1] <= passed


def leaf(issue):
    from .multi_queue import REPAIR
    if q.REPO == MOBILE and HARDWARE.search(issue['title'] + '\n' + (issue['body'] or '')):
        return False
    return (issue['state'] == 'open' and not issue.get('pull_request') and not issue['locked']
            and issue['user']['id'] == 61690719 and not issue['assignees'] and not issue['milestone']
            and issue.get('sub_issues_summary', {}).get('total') == 0
            and not any(x['name'].lower() not in {'bug', 'defect'} for x in issue['labels'])
            and not issue['reactions']['-1'] and not issue['reactions']['confused']
            and REPAIR.search(issue['title']) and not HOLD.search(issue['title'] + '\n' + (issue['body'] or '')))


def replay(api, state, solution):
    import owner_peer as peer

    def tree(ref):
        data = api('GET', q.ROOT + '/git/trees/' + ref + '?recursive=1', None)
        q.require(data['truncated'] is False)
        return {x['path']: x for x in data['tree'] if x['type'] != 'tree'}

    def read(row):
        q.require(row['type'] == 'blob' and row['mode'] == '100644' and row['size'] <= 262144)
        data = api('GET', q.ROOT + '/git/blobs/' + row['sha'], None)
        q.require(data['encoding'] == 'base64' and data['sha'] == row['sha'])
        return base64.b64decode(data['content']).decode()

    old, new = tree(state['revision']), tree(state['handoff']['head'])
    if old.keys() != new.keys():
        return False
    paths = {p for p in old if old[p] != new[p]}
    if not paths or not all(peer.allowed(q.SCOPE, p) for p in paths):
        return False
    return peer.checked({p: read(old[p]) for p in paths}, solution) == {p: read(new[p]) for p in paths}


def reviewed(api, state):
    import owner_peer as peer
    n = state['issue']
    issue = api('GET', q.ROOT + f'/issues/{n}', None)
    if not leaf(issue) or str(issue['id']) != state['approval'] or issue['html_url'] != state['url']:
        return False
    rows = list(q.pages(api, f'/issues/{n}/comments'))
    if any(not (identity.matches(r['user'], identity.ACTIONS) or identity.event_actor(r['user']))
           or r['updated_at'] != r['created_at'] or r['reactions']['-1'] or r['reactions']['confused'] for r in rows):
        return False
    order, solution, verdict = peer.read(rows, state)
    if not (order and solution and verdict and order['task'] == issue['title'] + '\n\n' + (issue['body'] or '')):
        return False
    peer.validate_review(order, solution, verdict)
    peer.distinct(order, solution)
    return (peer.digest(dict(order=order, solution=solution, verdict=verdict)) == state['consumed']
            and replay(api, state, solution))


def receipt(api, state):
    suffix = f"\n\nCloses #{state['issue']}"
    def original(method, path, body):
        q.require(method == 'GET')
        result = api(method, path, body)
        if path.startswith(q.ROOT + '/pulls?') and len(result) == 1:
            result = [dict(result[0], body=(result[0]['body'] or '').removesuffix(suffix))]
        return result
    return owner_reconcile.delivery(original, state)


def integrate(api, candidate):
    n = int(candidate['head']['ref'].split('-')[-1])
    state = q.status(api, n)
    if not (state and state['state'] == 'complete' and state.get('multi') is True and
            state.get('handoff', {}).get('digest') == state.get('receipt') and
            state['revision'] == os.environ['GITHUB_SHA']):
        return 'waiting for receipt or changed base'
    head = state['handoff']['head']
    num = candidate['number']
    path = q.ROOT + f'/pulls/{num}'
    def ready():
        signed = receipt(api, state)
        pr = api('GET', path, None)
        if not (signed and signed['number'] == num and pr['state'] == 'open'
                and pr['head']['sha'] == head and pr['base']['sha'] == state['revision']
                and pr['base']['ref'] == 'main' and pr['commits'] == 1
                and pr['title'] == signed['title'] and pr['body'] in (signed['body'], signed['body'] + f'\n\nCloses #{n}')
                and identity.worker(pr['user'], state['agent'])
                and all(pr[k]['repo']['id'] == PRODUCTS[q.REPO][0] for k in ('head', 'base'))
                and not any(pr[k] for k in ('comments', 'review_comments', 'assignees', 'labels',
                            'milestone', 'requested_reviewers', 'requested_teams', 'locked', 'auto_merge'))
                and not list(q.pages(api, f'/pulls/{num}/reviews'))
                and not list(q.pages(api, f'/issues/{num}/reactions'))
                and green(q.REPO, api('GET', q.ROOT + f'/commits/{head}/check-runs?filter=latest&per_page=100', None), head)
                and reviewed(api, state) and q.head(api, n) == state['oid']):
            return None
        return pr
    pr = ready()
    if not pr:
        return 'hold for checks, changed inputs or review'
    if pr['draft']:
        mutation = 'mutation($id:ID!){markPullRequestReadyForReview(input:{pullRequestId:$id}){pullRequest{id isDraft headRefOid baseRefOid}}}'
        reply = api('POST', '/graphql', dict(query=mutation, variables=dict(id=pr['node_id'])))
        q.require(not reply.get('errors') and reply['data']['markPullRequestReadyForReview']['pullRequest'] ==
                  dict(id=pr['node_id'], isDraft=False, headRefOid=head, baseRefOid=state['revision']))
        time.sleep(12)
        pr = ready()
        if not pr or pr['draft']:
            return 'hold after marking ready'
    if pr['mergeable'] is not True or pr['mergeable_state'] != 'clean':
        return 'waiting on branch policy'
    if api('GET', q.ROOT + '/git/ref/heads/main', None)['object']['sha'] != state['revision']:
        return 'base changed'
    result = api('PUT', path + '/merge', dict(sha=head, merge_method='squash'))
    q.require(result['merged'] is True and re.fullmatch(q.HEX40, result['sha']))
    query = 'query($id:ID!){node(id:$id){... on PullRequest{merged headRefOid mergeCommit{oid}}}}'
    saved = api('POST', '/graphql', dict(query=query, variables=dict(id=pr['node_id'])))
    q.require(not saved.get('errors') and saved['data']['node'] ==
              dict(merged=True, headRefOid=head, mergeCommit=dict(oid=result['sha'])))
    return 'merged'


def main():
    env = os.environ
    q.require(q.REPO in PRODUCTS and env['GITHUB_REPOSITORY_ID'] == str(PRODUCTS[q.REPO][0])
              and env['GITHUB_REF'] == 'refs/heads/main' and env['GITHUB_REF_PROTECTED'] == 'true'
              and env['GITHUB_EVENT_NAME'] in ('schedule', 'workflow_dispatch', 'workflow_run'))
    api = github_api(env.pop('GH_TOKEN'))
    errors = 0
    for pr in q.pages(api, '/pulls', state='open', base='main'):
        if not identity.event_actor(pr['user']) or not re.fullmatch('8i/repair-[1-9][0-9]*', pr['head']['ref']):
            continue
        try:
            outcome = integrate(api, pr)
            print(pr['number'], outcome, flush=True)
            if outcome == 'merged':
                with open(env['GITHUB_OUTPUT'], 'a') as output:
                    print('merged=true', file=output)
                break
        except Exception as exc:
            print(pr['number'], 'recheck required', type(exc).__name__, flush=True)
            errors += 1
    q.require(not errors)


if __name__ == '__main__':
    main()
