"""What a Centurion may attach to something it says: a page picture, data with its view, changed code lines or a diagram.

The model only chooses. Every address is built here from data that was read, so nothing it writes becomes a link.
"""
import base64
import calendar
import json
import re
from statistics import median
import time
from urllib.parse import quote

import coord_message
import owner_edits as edits
from owner_edits import REPO, SENSITIVE, _require

BRANCH = 'page-pictures'
RAW = f'https://raw.githubusercontent.com/{REPO}/{BRANCH}/'
CONTENTS = f'/repos/{REPO}/contents/'
PICTURE = re.compile(r'[a-z0-9-]{1,80}/\d{4}-\d\d-\d\d-\d{4}-(?:desktop|phone)\.jpg')
DEVICES = dict(desktop='桌面版', phone='手机版')
FILE_BYTES = 900_000
REFRESH_SECONDS = 1800
STALE_SECONDS = 7 * 86400
PICTURES = 2
SNIPPETS = 4
LINES = 12
ROWS = 6
HUNK = re.compile(r'@@ -\d+(?:,\d+)? \+(\d+)(?:,\d+)? @@')
VIEW = '打开同一个视图'
ATTACHED = re.compile(r'\n\n(?:\[?!\[([^\]\n]*)\]\(' + re.escape(RAW) + r'[^)\s]+\)(?:\]\([^)\s]+\))?|(https://github\.com/\S+#L\d+-L\d+)|(```mermaid\n.*?\n```)|'
                      r'(\*\*[^\n]+\*\*\n\n\|[^\[]*)\[' + VIEW + r'\]\([^)\s]+\))\s*\Z', re.S)
NOTE = (' 能指给同事看的，就不要堆文字。exhibits 里列出了你可以附上的证据：picture 是产品公开页面的真实截图，图片已经给你看了；'
        'data 是刚从这个仓库算出来的真实数字，会变成一张表，并带上能打开同一视图的链接；'
        'code 是这个 PR 改动的真实代码行；diagram 是你自己画的示意图，用 steps 写二到八条“从哪里到哪里”。'
        'show 填你选的那一个的 id，没有帮助就填 none，不画图时 steps 留空数组。附了证据，话就缩短到一两句，直接说要看图里、表里或代码里的哪一处。用 data 时说出是哪个数字让你这么想，不要自己另算或编数字。'
        '截图里看不到的不要说成看到了，只有手头的话题和证据真的有关才附。')


def _file(api, path, limit):
    row = api('GET', f'{CONTENTS}{path}?ref={BRANCH}', None)
    _require(row['encoding'] == 'base64' and 0 < row['size'] <= limit)
    return base64.b64decode(row['content'])


def _index(api, home):
    """One local copy of the list. A failed read leaves the last copy."""
    dest = home / '.page-pictures.json'
    try:
        if time.time() - dest.stat().st_mtime < REFRESH_SECONDS:
            return json.loads(dest.read_bytes())['pages']
    except (OSError, ValueError, KeyError):
        pass
    data = _file(api, 'index.json', FILE_BYTES)
    pages = json.loads(data)['pages']
    dest.write_bytes(data)
    return pages


def _pictures(api, home, slug, said):
    """The pages of this repository, or else of its organization. One that was shown here already is left out."""
    pages = _index(api, home)
    own = [p for p in pages if slug.lower() in (r.lower() for r in p['repositories'])]
    org = slug.lower().split('/')[0] + '/'
    found = []
    for page in own or [p for p in pages if any(r.lower().startswith(org) for r in p['repositories'])]:
        for device in DEVICES:
            shot = next(iter(page['shots'].get(device) or []), None)
            if shot and PICTURE.fullmatch(shot['path']) and shot['path'] not in said:
                found.append((shot['at'], page['url'], device, shot['path']))
    store = home / 'page-pictures'
    store.mkdir(mode=0o700, exist_ok=True)
    result = []
    for at, url, device, path in sorted(found, reverse=True)[:PICTURES]:
        local = store / path.replace('/', '_')
        if not local.exists():
            data = _file(api, path, FILE_BYTES)
            _require(data[:3] == b'\xff\xd8\xff')
            local.write_bytes(data)
        host = url.removeprefix('https://').rstrip('/')
        _require(re.fullmatch(r'https://[a-z0-9.-]+(?:/[\w./-]*)?', url))
        result.append(dict(kind='picture', page=host, device=DEVICES[device], taken=at, file=local,
                           markdown=f'[![{host} {DEVICES[device]}截图 {at[:10]}]({RAW}{path})]({url})', keep=dict(image=RAW + path)))
    for old in store.iterdir():
        if time.time() - old.stat().st_mtime > STALE_SECONDS and all(old != r['file'] for r in result):
            old.unlink()
    return result


def _snippets(api, slug, number, said):
    """The first changed lines of each file. GitHub shows such an address as code."""
    pull = api('GET', f'{api.root}/pulls/{number}', None)
    head = pull['head']
    if (head.get('repo') or {}).get('full_name', '').lower() != slug.lower():
        return []
    result = []
    for row in api('GET', f'{api.root}/pulls/{number}/files?per_page=30', None):
        patch, path = row.get('patch') or '', row['filename']
        match = HUNK.match(patch)
        if row['status'] == 'removed' or not match:
            continue
        line, lines = int(match[1]), []
        for text in patch.split('\n')[1:]:
            if text.startswith('@@'):
                break
            if text[:1] in ('-', '\\'):
                continue
            # Start close to the first change, not at the surrounding lines.
            if lines or text[:1] == '+':
                lines.append(text[1:][:200])
                if len(lines) == LINES:
                    break
            else:
                line += 1
        address = f'https://github.com/{slug}/blob/{head["sha"]}/{quote(path)}#L{line}-L{line + len(lines) - 1}'
        code = '\n'.join(lines)
        if len(lines) < 2 or address in said or SENSITIVE.search(path + '\n' + code):
            continue
        result.append(dict(kind='code', file=path, line=line, code=code, markdown=address))
        if len(result) == SNIPPETS:
            break
    return result


def _table(slug, title, first, columns, rows, view, said):
    """Rows of a label and its numbers, with the address where a colleague sees the same."""
    url = f'https://github.com/{slug}/{view}'
    kept = []
    for label, *numbers in rows:
        label = ' '.join(re.sub(r'[|`<>\[\]{}@*\\\\]', ' ', label).split())[:60]
        if label and not re.search(r'https?:', label, re.I) and not SENSITIVE.search(label):
            kept.append([label, *numbers])
    if len(kept) < 2 or url in said:
        return []
    kept = kept[:ROWS]
    lines = [f'**{title}**', '', '| ' + ' | '.join([first, *columns]) + ' |', '|---' + '|---:' * len(columns) + '|',
             *('| ' + ' | '.join(map(str, row)) + ' |' for row in kept), '', f'[{VIEW}]({url})']
    data = dict(title=title, columns=columns, rows=[dict(label=label, values=numbers) for label, *numbers in kept], url=url)
    return [dict(kind='data', title=title, columns=[first, *columns], rows=kept, markdown='\n'.join(lines), keep=dict(data=data))]


def _seconds(value):
    return calendar.timegm(time.strptime(value, '%Y-%m-%dT%H:%M:%SZ'))


def _checks(api, slug, said):
    """The latest finished runs on the default branch, the workflow that fails most first."""
    branch = quote(getattr(api, 'default_branch', 'main'), safe='')
    names = {}
    for run in api('GET', f'{api.root}/actions/runs?branch={branch}&status=completed&per_page=100', None)['workflow_runs']:
        # GitHub can change the end of an old run months later.
        if _seconds(run['updated_at']) - _seconds(run['run_started_at']) < 86400:
            names.setdefault(run['name'] or '', []).append(run)
    rows = [[name, sum(r['conclusion'] in ('failure', 'timed_out') for r in runs), len(runs),
             round(median(_seconds(r['updated_at']) - _seconds(r['run_started_at']) for r in runs) / 60, 1)] for name, runs in names.items()]
    count = sum(len(r) for r in names.values())
    return _table(slug, f'默认分支最近 {count} 次检查', '工作流', ['失败', '次数', '中位分钟'],
                  sorted(rows, key=lambda r: (-r[1], -r[3])), f'actions?query=branch%3A{branch}', said)


def _waiting(api, slug, said):
    """The open pull requests that wait the longest."""
    now = time.time()
    rows = [[f'{p["number"]} {p["title"]}', int((now - _seconds(p['created_at'])) // 86400)]
            for p in api('GET', f'{api.root}/pulls?state=open&sort=created&direction=asc&per_page=20', None)]
    return _table(slug, '等得最久的 PR', 'PR', ['已开天数'], rows, 'pulls?q=is%3Apr+is%3Aopen+sort%3Acreated-asc', said)


def _sizes(api, slug, number, said):
    """Where the change of this pull request is."""
    files = sorted(api('GET', f'{api.root}/pulls/{number}/files?per_page=100', None),
                   key=lambda f: -f['additions'] - f['deletions'])
    return _table(slug, f'PR {number} 改动最多的文件', '文件', ['增加', '删除'],
                  [[f['filename'][-60:], f['additions'], f['deletions']] for f in files], f'pull/{number}/files', said)


def _diagram(steps):
    names, lines = {}, []

    def text(value):
        value = ' '.join(re.sub(r'["`<>\[\]{}|#;@\\&]', ' ', value).split())[:40]
        _require(value and not re.search(r'https?:', value, re.I) and not SENSITIVE.search(value))
        return value

    _require(type(steps) is list and 2 <= len(steps) <= 8)
    for step in steps:
        a, b = (names.setdefault(text(step[end]), f'n{len(names)}') for end in ('from', 'to'))
        _require(a != b)
        label = f'|"{text(step["label"])}"|' if step['label'].strip() else ''
        lines.append(f'  {a} -->{label} {b}')
    return '\n'.join(['```mermaid', 'flowchart LR', *(f'  {i}["{name}"]' for name, i in names.items()), *lines, '```'])


class Exhibits:
    """What can be attached to one message. Reading it never fails the conversation."""

    def __init__(self, api, home, slug, pull=None, said=''):
        self.rows = {}
        reads = [lambda: _pictures(api, home, slug, said), lambda: _checks(api, slug, said), lambda: _waiting(api, slug, said)]
        if pull:
            reads += [lambda: _sizes(api, slug, pull, said), lambda: _snippets(api, slug, pull, said)]
        for read in reads:
            try:
                for row in read():
                    self.rows[f'{row["kind"]}{1 + sum(r["kind"] == row["kind"] for r in self.rows.values())}'] = row
            except Exception as exc:
                print('exhibits unavailable', slug, type(exc).__name__, flush=True)

    def images(self):
        """Keyword for the model turn, which then sees the pictures in the order of their ids."""
        files = [r['file'] for r in self.rows.values() if r['kind'] == 'picture']
        return dict(images=files) if files else {}

    def fields(self):
        step = dict(type='object', additionalProperties=False, required=['from', 'to', 'label'],
                    properties={k: dict(type='string') for k in ('from', 'to', 'label')})
        return dict(show=dict(type='string', enum=['none', *self.rows, 'diagram']), steps=dict(type='array', items=step))

    def data(self):
        hidden = ('markdown', 'keep')
        return dict(exhibits=[dict(id=i, **{k: v for k, v in r.items() if k not in hidden and (k, r['kind']) != ('file', 'picture')})
                              for i, r in self.rows.items()])

    def chosen(self, choice):
        """Markdown to put under the text, and what Hive shows of it. A diagram that is not usable is left out."""
        show = choice.get('show', 'none')
        if show in self.rows:
            return '\n\n' + self.rows[show]['markdown'], self.rows[show].get('keep', {})
        if show == 'diagram':
            try:
                return '\n\n' + _diagram(choice.get('steps')), {}
            except (edits.Rejected, KeyError, TypeError, AttributeError):
                pass
        return '', {}


def words(body):
    """A colleague's message for the next one to read: the text, with a short note of what was attached."""
    body = coord_message.CHAT.sub('', coord_message.visible(body))
    match = ATTACHED.search(body)
    if not match:
        return body
    note = match[1] and f'附图：{match[1]}' or match[2] and '附代码：' + match[2].split('/blob/')[-1].split('/', 1)[-1] or match[3] or '附数据：' + match[4].strip()
    return body[:match.start()] + f'\n（{note}）'
