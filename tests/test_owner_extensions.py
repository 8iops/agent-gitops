"""Image-native social, mail and project timing with no worker source overlays."""
import json
from pathlib import Path
import sys
from threading import Lock
from unittest.mock import Mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'runtime/agent-town'))
try:
    import coord_timing
    import owner_multi
    import owner_peer
    import owner_worker
finally:
    sys.path.pop(0)


def test_optional_private_note_never_enters_solution(tmp_path, monkeypatch):
    note = {}
    result = dict(plan=['需再验证'], changes=[], tokens=5, privateNote=dict(title='发现', body='待验证'))
    monkeypatch.setattr(owner_multi, '_request', Mock(return_value=result))
    public = owner_multi.solve('验收', {'a.py': 'pass'}, private_note=note)
    assert note == dict(title='发现', body='待验证')
    assert 'privateNote' not in public
    send = Mock(return_value=Mock(stdout=b'submitted ', returncode=0))
    monkeypatch.setattr(owner_peer.subprocess, 'run', send)
    for _ in range(2):
        owner_peer._send_note('/cli', note, 'https://github.com/example/app/issues/1', 'abc', tmp_path)
    assert send.call_count == 1


def test_noop_social_once(tmp_path, monkeypatch):
    author, agent = 'eclipse', 'aurora'
    login, uid = owner_worker.identity.account(author)
    url = 'https://github.com/example/app/issues/1'
    item = dict(number=1, title='问题', html_url=url, state='open')
    row = dict(id=1, user=dict(login=login, id=uid, type='Bot'), body='@aurora-of-8i 有进展吗',
               created_at='2026-01-02', updated_at='2026-01-02', html_url=url+'#issuecomment-1')
    ask = Mock(return_value=dict(action='none', text='', tokens=7))
    monkeypatch.setattr(owner_multi, '_request', ask)
    api = Mock(root='/repos/example/app')
    for _ in range(2):
        owner_worker.socialize(api, agent, Lock(), Mock(), tmp_path, item, [row], '2026-01-01')
    assert ask.call_count == 1
    # It looked for pictures, check runs and pull requests to talk about, once, and wrote nothing.
    assert {c.args[0] for c in api.call_args_list} == {'GET'} and len(api.call_args_list) <= 3


def test_sidecar_data_only_and_incremental(tmp_path, monkeypatch):
    calls = []

    def ask(prompt, schema, data):
        calls.append([p['number'] for p in data['projects']])
        return dict(rows=[dict(number=n, horizon='ongoing', action='no-op', reason='长期优化')
                          for n in calls[-1]])

    monkeypatch.setattr(owner_multi, '_request', ask)
    rows = [dict(key=str(n), number=n) for n in (1, 2)]
    lock = Lock()
    deadline = Mock()
    for step in range(4):
        if step == 3:
            rows[1]['updates'] = ['new']
        if step:
            (tmp_path/'date-request.json').write_text(json.dumps(dict(projects=rows)))
        coord_timing.review(lock, deadline, shared=tmp_path, home=tmp_path)
    assert calls == [[1, 2], [2]]
    assert deadline.call_count == 2
    assert not lock.locked()
