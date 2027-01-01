"""What a Centurion may attach to something it says: a page picture, changed code lines or a small diagram.

The model only chooses. Every address is built here from data that was read, so nothing it writes becomes a link.
"""
import base64
import json
import re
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
HUNK = re.compile(r'@@ -\d+(?:,\d+)? \+(\d+)(?:,\d+)? @@')
ATTACHED = re.compile(r'\n\n(?:!\[([^\]\n]*)\]\(' + re.escape(RAW) + r'[^)\s]+\)|(https://github\.com/\S+#L\d+-L\d+)|(```mermaid\n.*?\n```))\s*\Z', re.S)
NOTE = (' 能指给同事看的，就不要堆文字。exhibits 里列出了你可以附上的证据：picture 是产品公开页面的真实截图，图片已经给你看了；'
        'code 是这个 PR 改动的真实代码行；diagram 是你自己画的示意图，用 steps 写二到八条“从哪里到哪里”。'
        'show 填你选的那一个的 id，没有帮助就填 none，不画图时 steps 留空数组。附了证据，话就缩短到一两句，直接说要看图里或代码里的哪一处。'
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
        result.append(dict(kind='picture', page=host, device=DEVICES[device], taken=at, file=local,
                           markdown=f'![{host} {DEVICES[device]}截图 {at[:10]}]({RAW}{path})', image=RAW + path))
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
        for read in (lambda: _pictures(api, home, slug, said), lambda: _snippets(api, slug, pull, said) if pull else []):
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
        hidden = ('markdown', 'image')
        return dict(exhibits=[dict(id=i, **{k: v for k, v in r.items() if k not in hidden and (k, r['kind']) != ('file', 'picture')})
                              for i, r in self.rows.items()])

    def chosen(self, choice):
        """Markdown to put under the text and the picture's address. A diagram that is not usable is left out."""
        show = choice.get('show', 'none')
        if show in self.rows:
            return '\n\n' + self.rows[show]['markdown'], self.rows[show].get('image')
        if show == 'diagram':
            try:
                return '\n\n' + _diagram(choice.get('steps')), None
            except (edits.Rejected, KeyError, TypeError, AttributeError):
                pass
        return '', None


def words(body):
    """A colleague's message for the next one to read: the text, with a short note of what was attached."""
    body = coord_message.CHAT.sub('', coord_message.visible(body))
    match = ATTACHED.search(body)
    if not match:
        return body
    note = match[1] and f'附图：{match[1]}' or match[2] and '附代码：' + match[2].split('/blob/')[-1].split('/', 1)[-1] or match[3]
    return body[:match.start()] + f'\n（{note}）'
