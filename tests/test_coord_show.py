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


RUNS = [dict(name='ci', run_started_at='2027-01-01T10:00:00Z', updated_at=f'2027-01-01T10:0{m}:30Z', conclusion=c)
        for m, c in ((2, 'success'), (4, 'failure'), (6, 'success'))]
RUNS += [dict(RUNS[0], name='release | @x')]


def reader(files=(), head='re8ch/product', index=INDEX, runs=(), pulls=()):
    def api(method, path, data):
        assert method == 'GET'
        if path.startswith(s.CONTENTS):
            body = json.dumps(index).encode() if 'index.json' in path else JPEG
            return dict(encoding='base64', size=len(body), content=base64.b64encode(body).decode())
        if '/actions/runs' in path:
            return dict(workflow_runs=list(runs))
        if '/pulls?' in path:
            return list(pulls)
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
    image = image['image']
    assert image == s.RAW + SHOT and text == f'\n\n[![8i.fyi 手机版截图 2027-01-01]({image})](https://8i.fyi/)'
    assert s.words('看按钮' + text) == '看按钮\n（附图：8i.fyi 手机版截图 2027-01-01）'
    assert not s.Exhibits(reader(), tmp_path, 're8ch/product', said=text).rows
    assert not s.Exhibits(reader(), tmp_path, 'elsewhere/product').rows


def test_unexpected_picture_path_is_ignored(tmp_path):
    index = json.loads(json.dumps(INDEX).replace(SHOT, '../x.jpg'))
    assert not s.Exhibits(reader(index=index), tmp_path, 're8ch/product').rows


def test_code_starts_at_the_first_change(tmp_path):
    patch = '@@ -10,4 +10,5 @@ def f():\n same\n-old\n+new\n+more\n tail'
    files = [dict(filename='a b.py', status='modified', patch=patch, additions=2, deletions=1),
             dict(filename='gone.py', status='removed', patch=patch, additions=0, deletions=9),
             dict(filename='k.py', status='modified', patch=patch.replace('more', 'password = "x"'), additions=1, deletions=0)]
    show = s.Exhibits(reader(files), tmp_path, 're8ch/product', 7)
    assert [r for r in show.data()['exhibits'] if r['kind'] == 'code'] == [
        dict(id='code1', kind='code', file='a b.py', line=11, code='new\nmore\ntail')]
    text, image = show.chosen(dict(show='code1', steps=[]))
    assert image == {} and text == f'\n\nhttps://github.com/re8ch/product/blob/{"a" * 40}/a%20b.py#L11-L13'
    assert s.words('看这里' + text) == '看这里\n（附代码：a%20b.py#L11-L13）'
    assert 'code1' not in s.Exhibits(reader(files, head='fork/product'), tmp_path, 're8ch/product', 7).rows


def test_data_is_calculated_here_and_opens_the_same_view(tmp_path):
    pulls = [dict(number=3, title='旧的', created_at='2026-12-01T00:00:00Z'), dict(number=4, title='看 https://x', created_at='2026-12-02T00:00:00Z'),
             dict(number=5, title='新的', created_at='2026-12-03T00:00:00Z')]
    touched = dict(RUNS[0], name='old', updated_at='2027-04-17T10:00:00Z')
    api = reader(runs=[*RUNS, touched], pulls=pulls)
    show = s.Exhibits(api, tmp_path, 're8ch/product')
    checks, waiting = (show.data()['exhibits'][i] for i in (1, 2))
    assert checks == dict(id='data1', kind='data', title='默认分支最近 4 次检查', columns=['工作流', '失败', '次数', '中位分钟'],
                          rows=[['ci', 1, 3, 4.5], ['release x', 0, 1, 2.5]])
    assert [r[0] for r in waiting['rows']] == ['3 旧的', '5 新的'] and waiting['rows'][0][1] > 20
    text, shown = show.chosen(dict(show='data1', steps=[]))
    url = 'https://github.com/re8ch/product/actions?query=branch%3Amain'
    assert text == ('\n\n**默认分支最近 4 次检查**\n\n| 工作流 | 失败 | 次数 | 中位分钟 |\n|---|---:|---:|---:|\n'
                    f'| ci | 1 | 3 | 4.5 |\n| release x | 0 | 1 | 2.5 |\n\n[打开同一个视图]({url})')
    assert shown == dict(data=dict(title='默认分支最近 4 次检查', columns=['失败', '次数', '中位分钟'], url=url,
                                   rows=[dict(label='ci', values=[1, 3, 4.5]), dict(label='release x', values=[0, 1, 2.5])]))
    heard = s.words('ci 慢' + text)
    assert heard.startswith('ci 慢\n（附数据：**默认分支') and '| ci | 1 | 3 | 4.5 |' in heard and 'http' not in heard
    assert all(r['kind'] != 'data' or 'PR' in r['title'] for r in s.Exhibits(api, tmp_path, 're8ch/product', said=text).rows.values())
    owner_multi.said(tmp_path, 'nebula', 're8ch/product', 1, 'x', 'ci 慢', **shown)
    assert owner_multi.turns(tmp_path, d.time.time() + 1, owner_multi.SAID)[0]['data'] == shown['data']


def test_sizes_of_a_pull_request(tmp_path):
    files = [dict(filename=n, status='modified', additions=a, deletions=1) for n, a in (('small.py', 1), ('big.py', 90))]
    show = s.Exhibits(reader(files), tmp_path, 're8ch/product', 7)
    assert show.rows['data1']['rows'] == [['big.py', 90, 1], ['small.py', 1, 1]]
    assert show.rows['data1']['markdown'].endswith('(https://github.com/re8ch/product/pull/7/files)')


def test_diagram_is_written_here_from_plain_names(tmp_path):
    show = s.Exhibits(Mock(side_effect=OSError), tmp_path, 're8ch/product')
    steps = [{'from': '提交"]; click', 'to': '检查', 'label': ''}, {'from': '检查', 'to': '发布', 'label': '通过'}]
    text, _ = show.chosen(dict(show='diagram', steps=steps))
    assert text == ('\n\n```mermaid\nflowchart LR\n  n0["提交 click"]\n  n1["检查"]\n  n2["发布"]\n'
                    '  n0 --> n1\n  n1 -->|"通过"| n2\n```')
    assert s.words('先看图' + text).startswith('先看图\n（```mermaid')
    for bad in ([], steps[:1], [{'from': 'https://x', 'to': 'b', 'label': ''}] * 2, None):
        assert show.chosen(dict(show='diagram', steps=bad)) == ('', {})
    assert show.chosen(dict(show='picture9')) == ('', {})


def test_topic_in_a_discussion_carries_its_picture(repo, tmp_path, monkeypatch):
    ask, read = type(repo).__call__, reader()
    monkeypatch.setattr(type(repo), '__call__', lambda self, m, p, b: ask(self, m, p, b) if m == 'POST' else read(m, p, b))
    repo.turn.side_effect = lambda *a, **k: dict(title='手机版的按钮', text='第一屏看不到按钮，你会挪上来吗？', colleague='nebula',
                                                 show='picture1', steps=[], tokens=5)
    visit(repo, 'eclipse', tmp_path)
    assert repo.topics[0]['body'].endswith(f'你会挪上来吗？\n\n[![8i.fyi 手机版截图 2027-01-01]({s.RAW}{SHOT})](https://8i.fyi/)')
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
