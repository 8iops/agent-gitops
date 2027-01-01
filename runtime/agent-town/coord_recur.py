"""A workflow that keeps failing becomes an Issue, and later runs decide whether it was solved.

No model is asked. The rules only read finished runs, so neither a claim nor silence closes an Issue,
and a workflow that no longer runs is never counted as solved.
"""
from collections import Counter
import calendar
import re
import time
from urllib.parse import quote

import owner_edits as edits
from owner_edits import REPO, _require

LABEL = 'recurring-failure'
EVERY = 1800
BAD = {'failure', 'timed_out', 'startup_failure'}
RECENT = 10
LEAST = 5
AGAIN = 3
SOLVED = 5
FRESH_SECONDS = 3 * 86400
DAY = 86400
SAMPLES = 3
MARK = re.compile(r'\A<!-- 8i-recurring-v1:([1-9][0-9]*) -->\n')


def _seconds(value):
    return calendar.timegm(time.strptime(value, '%Y-%m-%dT%H:%M:%SZ'))


def _clean(text):
    """A name from a workflow file is data. It gets no Markdown, mention or address."""
    text = ' '.join(re.sub(r'[|`<>\[\]{}@*#\\]', ' ', text or '').split())[:80]
    return '未命名' if not text or re.search(r'https?:', text, re.I) or edits.SENSITIVE.search(text) else text


def judged(runs):
    """Newest first. Skipped and cancelled runs say nothing."""
    return sorted((r for r in runs if r['conclusion'] == 'success' or r['conclusion'] in BAD),
                  key=lambda r: (r['created_at'], r['id']), reverse=True)


def broken(runs, least=LEAST):
    """Half of the latest runs failed, and so did the newest."""
    runs = runs[:RECENT]
    return len(runs) >= least and runs[0]['conclusion'] in BAD and 2 * sum(r['conclusion'] in BAD for r in runs) >= len(runs)


def solved(runs, since):
    """Only an unbroken row of successes that started after the Issue counts."""
    runs = runs[:SOLVED]
    return len(runs) == SOLVED and all(r['conclusion'] == 'success' and r['created_at'] > since for r in runs)


def _runs(api, root, branch, workflow=None, count=100):
    where = f'/actions/workflows/{workflow}/runs' if workflow else '/actions/runs'
    return judged(api('GET', f'{root}{where}?branch={branch}&status=completed&per_page={count}', None)['workflow_runs'])


def _steps(api, root, runs):
    """Where the newest failures stopped."""
    found = Counter()
    for run in runs[:SAMPLES]:
        for job in api('GET', f'{root}/actions/runs/{run["id"]}/jobs?per_page=100', None)['jobs']:
            if job['conclusion'] in BAD:
                step = next((s['name'] for s in job.get('steps') or [] if s['conclusion'] in BAD), '')
                found[_clean(job['name']), _clean(step) if step else '没有开始执行'] += 1
    return found.most_common(5)


def _links(slug, runs):
    return '、'.join(f'[{r["created_at"][:16].replace("T", " ")} UTC](https://github.com/{slug}/actions/runs/{r["id"]})' for r in runs[:SAMPLES])


def _body(api, root, slug, branch, runs):
    bad = [r for r in runs if r['conclusion'] in BAD]
    good = next((r for r in runs if r['conclusion'] == 'success'), None)
    steps = _steps(api, root, bad)
    workflow = runs[0]['workflow_id']
    lines = [f'<!-- 8i-recurring-v1:{workflow} -->',
             f'默认分支上的“{_clean(runs[0]["name"])}”最近 {len(runs)} 次运行里失败了 {len(bad)} 次，最新一次也失败了。', '',
             f'- 最近的失败：{_links(slug, bad)}',
             f'- 最近一次成功：{_links(slug, [good]) if good else "这些运行里没有"}']
    if steps:
        lines += ['', f'| 最近 {min(len(bad), SAMPLES)} 次失败停在哪里 | 步骤 | 次数 |', '|---|---|---:|',
                  *(f'| {job} | {step} | {count} |' for (job, step), count in steps)]
    path = (runs[0].get('path') or '').split('@')[0].rsplit('/', 1)[-1]
    if re.fullmatch(r'[\w.-]+\.ya?ml', path):
        lines += ['', f'[打开同一个视图](https://github.com/{slug}/actions/workflows/{path}?query=branch%3A{branch})']
    lines += ['', '谁来改都可以。是否解决只看之后的真实运行：'
              f'连续成功 {SOLVED} 次会自动关闭，关闭后又反复失败会重新打开，停用工作流不算解决。不打算处理的话，用“not planned”关闭，就不会再提醒。']
    body = '\n'.join(lines)
    _require(len(body) <= 8192)
    return body


def _say(api, issue, text):
    api('POST', f'{issue}/comments', dict(body=text))


def _recheck(api, root, slug, branch, issue, workflow):
    runs = _runs(api, root, branch, workflow, 50)
    route = f'{root}/issues/{issue["number"]}'
    if issue['state'] == 'open':
        if not solved(runs, issue['created_at']):
            return None
        days = max(1, round((time.time() - _seconds(issue['created_at'])) / DAY))
        api('PATCH', route, dict(state='closed', state_reason='completed'))
        _say(api, route, f'已经连续成功 {SOLVED} 次：{_links(slug, runs)}。从记录到消失约 {days} 天，先关闭，以后再反复失败会重新打开。')
        return 'solved'
    if issue.get('state_reason') == 'not_planned' or not issue.get('closed_at'):
        return None
    later = [r for r in runs if r['created_at'] > issue['closed_at']]
    if not broken(later, AGAIN):
        return None
    bad = [r for r in later if r['conclusion'] in BAD]
    api('PATCH', route, dict(state='open', state_reason='reopened'))
    _say(api, route, f'又出现了：关闭之后的 {len(later)} 次运行里失败了 {len(bad)} 次，例如 {_links(slug, bad)}。')
    return 'returned'


def check(api, now=None):
    """One repository. Returns what changed, for the log."""
    now = time.time() if now is None else now
    root = getattr(api, 'root', '/repos/' + REPO)
    slug = root.removeprefix('/repos/')
    branch = quote(getattr(api, 'default_branch', 'main'), safe='')
    known, done, newest = set(), [], 0
    for issue in api('GET', f'{root}/issues?labels={LABEL}&state=all&per_page=100', None):
        # Anyone can write the marker, but only a member can set the label.
        match = None if 'pull_request' in issue else MARK.match(issue.get('body') or '')
        if not match or int(match[1]) in known:
            continue
        known.add(int(match[1]))
        newest = max(newest, _seconds(issue['created_at']))
        if not issue.get('locked'):
            result = _recheck(api, root, slug, branch, issue, int(match[1]))
            if result:
                done.append((result, issue['number']))
    if now - newest < DAY:
        return done
    groups = {}
    for run in _runs(api, root, branch):
        groups.setdefault(run['workflow_id'], []).append(run)
    # The workflow that fails most comes first. A rare one is read from its own list.
    for workflow, seen in sorted(groups.items(), key=lambda g: -sum(r['conclusion'] in BAD for r in g[1])):
        if workflow in known or seen[0]['conclusion'] not in BAD or now - _seconds(seen[0]['created_at']) > FRESH_SECONDS:
            continue
        runs = _runs(api, root, branch, workflow)
        if not broken(runs):
            continue
        made = api('POST', f'{root}/issues', dict(title=f'反复失败：{_clean(runs[0]["name"])}', labels=[LABEL],
                                                 body=_body(api, root, slug, branch, runs)))
        done.append(('found', made['number']))
        break
    return done


def visit(scopes, sessions, agent):
    """One worker looks after a repository each day, the same one that reads its work."""
    from owner_worker import scout
    for scope in scopes:
        if scout(scope) != agent:
            continue
        try:
            for result, number in check(sessions.get(scope)):
                print('owner-recurring', result, scope, agent, number, flush=True)
        except Exception as exc:
            sessions.drop(scope)
            print('owner-recurring unavailable', scope, agent, type(exc).__name__, flush=True)
