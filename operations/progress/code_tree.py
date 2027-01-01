"""Render merged work across public repositories as one tree, newest first."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import re
import sys
from urllib.request import Request, urlopen

ORGS = ('re8ch', '8iops', 'pillars-infra', 'strata-silica', 'biziops', 'siren-observer', 'bifurcate-systems',
        'anysiteonearth', 'garageband-mcp', 'seeisbelieving', 'asymmachine', 'motor-muscle-sim', 'helio-logistics')
DAYS = 7
TITLE = 90
AGENT_BYTES = 4500
OWN_BYTES = 1500
PER_REPOSITORY = 3
REFERENCE = re.compile(
    r'(?<![\w./-])(?:https://github\.com/)?([A-Za-z0-9-]+/[A-Za-z0-9_.-]+?)(?:#|/(?:pull|issues)/)([1-9]\d*)\b')
SECRET = re.compile(r'-----BEGIN|\bgh[pousr]_|github_pat_|\bsk-[\w-]{16,}|Bearer\s+\S{10,}|://[^/\s]+:[^/\s]+@')


def api(path):
    headers = {'Accept': 'application/vnd.github+json', 'User-Agent': 'code-tree'}
    if os.getenv('GH_TOKEN'):
        headers['Authorization'] = 'Bearer ' + os.environ['GH_TOKEN']
    with urlopen(Request('https://api.github.com' + path, headers=headers), timeout=30) as reply:
        return json.load(reply)


def pages(path):
    for page in range(1, 11):
        rows = api(f'{path}&per_page=100&page={page}')
        yield from rows
        if len(rows) < 100:
            return
    raise ValueError('too many rows: ' + path)


def repositories(orgs):
    """Public, active repositories only. Everything later is limited to this list."""
    for org in orgs:
        for row in pages(f'/orgs/{org}/repos?type=public'):
            if row['private'] is False and not row['archived'] and not row['fork']:
                yield row['full_name']


def merged(slug, since):
    """Merged PRs of one repository. Rows arrive by last update, so older ones end the read."""
    rows = []
    for page in range(1, 6):
        batch = api(f'/repos/{slug}/pulls?state=closed&sort=updated&direction=desc&per_page=100&page={page}')
        rows += [r for r in batch if r['merged_at'] and r['merged_at'] >= since]
        if len(batch) < 100 or batch[-1]['updated_at'] < since:
            break
    return [dict(repo=slug, number=r['number'], at=r['merged_at'], title=r['title'], body=r['body'] or '')
            for r in rows]


def build(rows, public):
    """Reduce PRs to titles and references. References to anything not public are dropped."""
    names = {slug.lower(): slug for slug in public}
    items = {}
    for row in rows:
        title = ' '.join(row['title'].split())
        if row['repo'].lower() not in names or SECRET.search(title):
            continue
        # A title may itself name a repository that is not public.
        if any(slug.lower() not in names for slug, _ in REFERENCE.findall(title)):
            continue
        refs = []
        for slug, number in REFERENCE.findall(title + '\n' + row['body']):
            slug = names.get(slug.lower())
            ref = f'{slug}#{number}'
            if slug and slug != row['repo'] and ref not in refs:
                refs.append(ref)
        items[f"{row['repo']}#{row['number']}"] = dict(
            repo=row['repo'], number=row['number'], at=row['at'],
            title=title if len(title) <= TITLE else title[:TITLE - 1] + '…', refs=refs[:5])
    return sorted(items.values(), key=lambda i: (i['at'], i['repo'], i['number']), reverse=True)


def groups(items):
    """Same title in many repositories is one change. Returns (item, other repositories)."""
    seen, out = {}, []
    for item in items:
        key = re.sub(r'\s*\(#\d+\)', '', item['title']).lower()
        if key in seen and item['repo'] != seen[key][0]['repo']:
            if item['repo'] not in seen[key][1]:
                seen[key][1].append(item['repo'])
            continue
        seen[key] = (item, [])
        out.append(seen[key])
    return out


def text(items, limit):
    """Plain tree for a prompt or a code block. Whole entries only, never more than limit bytes."""
    lines, size, day = [], 0, None
    for item, others in groups(items):
        entry = []
        if item['at'][:10] != day:
            entry.append(item['at'][:10])
        more = f' (+{len(others)} repos)' if others else ''
        entry.append(f"{item['at'][11:16]} ◆ {item['repo']}#{item['number']}{more} {item['title']}")
        for n, ref in enumerate(item['refs']):
            entry.append(f"      {'└' if n == len(item['refs']) - 1 else '├'}─ {ref}")
        cost = sum(len(line.encode()) + 1 for line in entry)
        if size + cost > limit:
            break
        day, size = item['at'][:10], size + cost
        lines += entry
    return '\n'.join(lines)


def spread(items, most):
    """The latest few of each repository, so a busy one does not hide the others."""
    count, out = {}, []
    for item in items:
        count[item['repo']] = count.get(item['repo'], 0) + 1
        if count[item['repo']] <= most:
            out.append(dict(item, refs=item['refs'][:2]))
    return out


def page(items, now, count):
    """Human page. Titles are data, so they stay inside a code block."""
    body = text(items, 200_000).replace('```', "'''")
    active = {}
    for item in items:
        active[item['repo']] = active.get(item['repo'], 0) + 1
    table = '\n'.join(f'| [{slug}](https://github.com/{slug}/pulls?q=is%3Apr+is%3Amerged+sort%3Aupdated-desc) | {n} |'
                      for slug, n in sorted(active.items(), key=lambda i: (-i[1], i[0])))
    return (f'# 跨仓库 code tree\n\n过去 {DAYS} 天合并的 PR，最新在上，时间为 UTC。◆ 是合并，缩进的分支是它引用的其他仓库的 PR 或 Issue。\n'
            f'只含公开仓库。由 [code_tree.py](https://github.com/8iops/agent-gitops/blob/main/operations/progress/code_tree.py) '
            f'自动生成，请不要手改。\n\n更新于 {now}，读取 {count} 个仓库，合并 {len(items)} 个 PR。\n\n'
            f'```text\n{body}\n```\n\n## 各仓库合并数\n\n| 仓库 | 合并 |\n| --- | ---: |\n{table}\n')


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('out', type=Path)
    args = parser.parse_args()
    now = datetime.now(timezone.utc)
    since = (now - timedelta(days=DAYS)).strftime('%Y-%m-%dT%H:%M:%SZ')
    public = sorted(set(repositories(ORGS)))
    with ThreadPoolExecutor(8) as pool:
        # One unreadable repository fails the run. The previous tree then stays in place.
        rows = [row for part in pool.map(lambda slug: merged(slug, since), public) for row in part]
    items = build(rows, public)
    stamp = now.strftime('%Y-%m-%dT%H:%M:%SZ')
    brief = text(spread(items, PER_REPOSITORY), AGENT_BYTES)
    own = {slug.lower(): text([i for i in items if i['repo'] == slug], OWN_BYTES)
           for slug in sorted({i['repo'] for i in items})}
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / 'README.md').write_text(page(items, stamp, len(public)))
    (args.out / 'tree.json').write_text(json.dumps(
        dict(generatedAt=stamp, days=DAYS, repositories=len(public), merged=len(items), text=brief,
             byRepository=own),
        ensure_ascii=False, indent=1) + '\n')
    print(json.dumps(dict(
        repositories=len(public), merged=len(items), linked=sum(bool(i['refs']) for i in items),
        agentBytes=len(brief.encode()), shown=brief.count(' ◆ '),
        ownBytesMax=max((len(t.encode()) for t in own.values()), default=0),
        sourceBytes=sum(len((r['title'] + r['body']).encode()) for r in rows))), file=sys.stderr)


if __name__ == '__main__':
    main()
