"""Centurions attach pictures, code lines and diagrams. No network."""
import base64
import json
from pathlib import Path
import sys
from threading import Lock
from unittest.mock import Mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'runtime/agent-town'))
try:
    import coord_discussion as d
    import coord_show as s
    import owner_edits
    import owner_multi
finally:
    sys.path.pop(0)
from test_coord_discussion import repo, visit  # noqa: F401

SHOT = '8i-fyi/2027-01-01-0541-phone.jpg'
JPEG = b'\xff\xd8\xff picture'
INDEX = dict(pages=[dict(url='https://8i.fyi/', repositories=['re8ch/other'],
                         shots=dict(phone=[dict(path=SHOT, at='2027-01-01T05:41:00Z', changed=1.0)]))])


def reader(files=(), head='re8ch/product', index=INDEX):
    def api(method, path, data):
        assert method == 'GET'
        if path.startswith(s.CONTENTS):
            body = json.dumps(index).encode() if 'index.json' in path else JPEG
            return dict(encoding='base64', size=len(body), content=base64.b64encode(body).decode())
        if path.endswith('/pulls/7'):
            return dict(head=dict(sha='a' * 40, repo=dict(full_name=head)))
        return list(files)
    api.root = '/repos/re8ch/product'
    return api


def test_picture_of_the_same_organization_is_seen_and_attached(tmp_path):
    show = s.Exhibits(reader(), tmp_path, 're8ch/product')
    assert show.images()['images'][0].read_bytes() == JPEG
    assert show.data() == dict(exhibits=[dict(id='picture1', kind='picture', page='8i.fyi', device='手机版',
                                              taken='2027-01-01T05:41:00Z')])
    assert show.fields()['show']['enum'] == ['none', 'picture1', 'diagram']
    text, image = show.chosen(dict(show='picture1', steps=[]))
    assert image == s.RAW + SHOT and text == f'\n\n![8i.fyi 手机版截图 2027-01-01]({image})'
    assert s.words('看按钮' + text) == '看按钮\n（附图：8i.fyi 手机版截图 2027-01-01）'
    assert not s.Exhibits(reader(), tmp_path, 're8ch/product', said=text).rows
    assert not s.Exhibits(reader(), tmp_path, 'elsewhere/product').rows


def test_unexpected_picture_path_is_ignored(tmp_path):
    index = json.loads(json.dumps(INDEX).replace(SHOT, '../x.jpg'))
    assert not s.Exhibits(reader(index=index), tmp_path, 're8ch/product').rows


def test_code_starts_at_the_first_change(tmp_path):
    patch = '@@ -10,4 +10,5 @@ def f():\n same\n-old\n+new\n+more\n tail'
    files = [dict(filename='a b.py', status='modified', patch=patch),
             dict(filename='gone.py', status='removed', patch=patch),
             dict(filename='k.py', status='modified', patch=patch.replace('more', 'password = "x"'))]
    show = s.Exhibits(reader(files), tmp_path, 're8ch/product', 7)
    assert [r for r in show.data()['exhibits'] if r['kind'] == 'code'] == [
        dict(id='code1', kind='code', file='a b.py', line=11, code='new\nmore\ntail')]
    text, image = show.chosen(dict(show='code1', steps=[]))
    assert image is None and text == f'\n\nhttps://github.com/re8ch/product/blob/{"a" * 40}/a%20b.py#L11-L13'
    assert s.words('看这里' + text) == '看这里\n（附代码：a%20b.py#L11-L13）'
    assert 'code1' not in s.Exhibits(reader(files, head='fork/product'), tmp_path, 're8ch/product', 7).rows


def test_diagram_is_written_here_from_plain_names(tmp_path):
    show = s.Exhibits(Mock(side_effect=OSError), tmp_path, 're8ch/product')
    steps = [{'from': '提交"]; click', 'to': '检查', 'label': ''}, {'from': '检查', 'to': '发布', 'label': '通过'}]
    text, _ = show.chosen(dict(show='diagram', steps=steps))
    assert text == ('\n\n```mermaid\nflowchart LR\n  n0["提交 click"]\n  n1["检查"]\n  n2["发布"]\n'
                    '  n0 --> n1\n  n1 -->|"通过"| n2\n```')
    assert s.words('先看图' + text).startswith('先看图\n（```mermaid')
    for bad in ([], steps[:1], [{'from': 'https://x', 'to': 'b', 'label': ''}] * 2, None):
        assert show.chosen(dict(show='diagram', steps=bad)) == ('', None)
    assert show.chosen(dict(show='picture9')) == ('', None)


def test_topic_in_a_discussion_carries_its_picture(repo, tmp_path, monkeypatch):
    ask, read = type(repo).__call__, reader()
    monkeypatch.setattr(type(repo), '__call__', lambda self, m, p, b: ask(self, m, p, b) if m == 'POST' else read(m, p, b))
    repo.turn.side_effect = lambda *a, **k: dict(title='手机版的按钮', text='第一屏看不到按钮，你会挪上来吗？', colleague='nebula',
                                                 show='picture1', steps=[], tokens=5)
    visit(repo, 'eclipse', tmp_path)
    assert repo.topics[0]['body'].endswith(f'你会挪上来吗？\n\n![8i.fyi 手机版截图 2027-01-01]({s.RAW}{SHOT})')
    assert len(repo.turn.call_args.kwargs['images']) == 1
    assert owner_multi.turns(tmp_path / 'eclipse', d.time.time() + 1, owner_multi.SAID)[0]['image'] == s.RAW + SHOT


def test_turn_receives_local_pictures():
    channel = Mock()
    channel.request.side_effect = [None, dict(account=dict(type='chatgpt')), dict(thread=dict(id='t'))]
    channel.receive.side_effect = StopIteration
    try:
        owner_edits._turn(channel, '/tmp', 'hi', schema={}, documentation=False, images=[Path('/owner/a.jpg')])
    except owner_edits.Unconfirmed:
        pass
    sent = next(c.args[2] for c in channel.send.call_args_list if c.args[1] == 'turn/start')
    assert sent['input'] == [dict(type='text', text='hi'), dict(type='localImage', path='/owner/a.jpg')]
