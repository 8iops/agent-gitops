"""One scout per repository and day, and bounded talk between colleagues. No network."""
from collections import Counter
import json
from pathlib import Path
import sys
from threading import Lock
from unittest.mock import Mock

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'runtime/agent-town'))
try:
    import coord_github
    import coord_tree  # imported by the worker on first use
    import owner_multi
    import owner_worker as w
finally:
    sys.path.pop(0)

WEB = 'https://github.com/re8ch/product/issues/1'


def bot(name):
    login, uid = w.identity.account(name)
    return dict(type='Bot', login=login, id=uid)


def said(cid, author, to=None, text='看法', verb='回复'):
    body = f'<!-- 8i-coordinator-v1:{cid:064x} -->\n[{verb} {to.capitalize()}]({WEB}#issuecomment-1)：{text}' if to else text
    return dict(id=cid, user=bot(author), body=body, created_at='2026-01-02', updated_at='2026-01-02',
                html_url=f'{WEB}#issuecomment-{cid}')


def test_one_scout_per_day_and_rotation():
    scopes = [f'org/id-{n}' for n in range(40)]
    for scope in scopes:
        assert w.scout(scope, 5) == w.scout(scope, 5)
        assert len({w.scout(scope, day) for day in range(60)}) > 5
    load = Counter(w.scout(s, d) for s in scopes for d in range(30))
    assert set(load) == set(w.identity.WORKERS) and max(load.values()) < 2 * min(load.values())


def test_round_lets_only_the_scout_choose(monkeypatch):
    calls = {}
    scope = 'org/id-1'
    monkeypatch.setitem(w.edits.PRODUCTS, scope, 'product')
    monkeypatch.setitem(sys.modules, 'coord_scopes', Mock(trusted=Mock(return_value=True)))
    monkeypatch.setitem(sys.modules, 'coord_timing', Mock())
    monkeypatch.setattr(w, 'discover', lambda api, agent, lock, deadline, home, chooses: calls.update({agent: chooses}))
    for agent in w.identity.WORKERS:
        w.discover_round([scope], Mock(), agent, Lock(), Mock())
    assert [a for a, chooses in calls.items() if chooses] == [w.scout(scope)]


@pytest.fixture
def repo(monkeypatch):
    item = dict(number=1, locked=False, title='Repair', body='description', labels=[], assignees=[], state='open',
                comments=1, updated_at='now', user=dict(login='owner'), html_url=WEB)

    class Repo:
        root, scope = '/repos/re8ch/product', 're8ch/id-1386797500'
        rows = [dict(id=1, user=dict(type='User', login='owner'), body='note')]

        def __call__(self, method, route, data):
            assert method == 'GET'
            if 'matching-refs' in route:
                return []
            if '/issues/comments?' in route:
                return [dict(issue_url='x/1')]
            return self.rows if '/comments?' in route else [item]

    api = Repo()
    api.item = item
    api.turn = Mock(return_value=dict(issue=0, tokens=4, reason='', askIssue=1, askColleague='nebula',
                                      ask='这里为什么不校验空值？'))
    api.send = Mock()
    monkeypatch.setenv('CENTURION_DAILY_CHATS', '0')
    monkeypatch.setattr(w, 'covered', lambda *args: set())
    monkeypatch.setattr(w, 'socialize', lambda *args: None)
    monkeypatch.setattr(owner_multi, '_request', api.turn)
    monkeypatch.setattr(coord_github, 'send', api.send)
    return api


def test_daily_chat_once_then_off(repo, tmp_path, monkeypatch):
    monkeypatch.setenv('CENTURION_DAILY_CHATS', '1')
    monkeypatch.setitem(repo.turn.return_value, 'askIssue', 0)
    w.discover(repo, 'aurora', Lock(), Mock(), tmp_path)
    assert repo.turn.call_count == 2 and repo.send.call_count == 1
    w.discover(repo, 'aurora', Lock(), Mock(), tmp_path)
    w.discover(repo, 'zenith', Lock(), Mock(), tmp_path, False)
    assert repo.turn.call_count == 2
    # The next day another Issue is needed. This one was already discussed.
    for marker in tmp_path.glob('.chat-*'):
        marker.unlink()
    w.discover(repo, 'aurora', Lock(), Mock(), tmp_path)
    assert repo.turn.call_count == 2


def test_others_do_not_pay_and_the_scout_asks_a_colleague(repo, tmp_path):
    w.discover(repo, 'aurora', Lock(), Mock(), tmp_path, False)
    repo.turn.assert_not_called()
    w.discover(repo, 'aurora', Lock(), Mock(), tmp_path)
    target, body, key = repo.send.call_args.args[1:]
    assert target == dict(repository='re8ch/product', number=1, kind='issue')
    assert body == f'[问 Nebula]({WEB})：这里为什么不校验空值？' and len(key) == 64
    # The colleague's answer is talk. It must not buy another selection turn.
    repo.item['comments'] = 2
    repo.rows = [*repo.rows, said(2, 'nebula', 'aurora')]
    w.discover(repo, 'aurora', Lock(), Mock(), tmp_path)
    assert repo.turn.call_count == repo.send.call_count == 1


@pytest.mark.parametrize('ask', ['看 https://example.com', '问 @someone', ''])
def test_unsafe_question_is_not_posted(repo, tmp_path, ask):
    repo.turn.return_value['ask'] = ask
    w.discover(repo, 'aurora', Lock(), Mock(), tmp_path)
    repo.send.assert_not_called()


def test_talk_goes_back_and_forth_then_widens_then_ends():
    rows = [said(1, 'aurora', 'nebula', verb='问')]
    speakers = []
    while True:
        author = next(a for a in w.identity.WORKERS if w.identity.worker(rows[-1]['user'], a))
        speaker = w.next_speaker(rows, author, '/repos/re8ch/product', 1)
        if not speaker:
            break
        assert speaker != author
        speakers.append(speaker)
        rows.append(said(len(rows) + 1, speaker, author))
    assert len(rows) == w.CHAT_TURNS and speakers[:2] == ['nebula', 'aurora']
    assert speakers[2] not in ('nebula', 'aurora')
    # A new comment by a person or a work step opens a fresh exchange.
    rows.append(said(99, 'zenith', text='我先核实空值。'))
    assert w.next_speaker(rows, 'zenith', '/repos/re8ch/product', 1)


def test_reply_sees_the_conversation(tmp_path, monkeypatch):
    item = dict(number=1, title='问题', body='空值丢失', html_url=WEB, state='open')
    rows = [said(1, 'aurora', 'nebula', '你怎么看？', '问')]
    ask = Mock(return_value=dict(action='none', text='', tokens=7))
    monkeypatch.setattr(owner_multi, '_request', ask)
    api = Mock(root='/repos/re8ch/product')
    for agent in w.identity.WORKERS:
        w.socialize(api, agent, Lock(), Mock(), tmp_path, item, rows, '2026-01-01')
    data = ask.call_args.args[2]
    assert ask.call_count == 1 and data['agent'] == 'nebula' and data['comment'] == '你怎么看？'
    assert data['description'] == '空值丢失' and json.dumps(data).count('8i-coordinator') == 0


def test_activity_counts_one_day_and_names_the_latest_work(tmp_path):
    assert owner_multi.activity(tmp_path) is None
    now = 1_800_000_000
    rows = [dict(at=now - 90000, kind='solve', tokens=9), dict(at=now - 50, kind='solve', tokens=90, repository='a/b', number=7),
            dict(at=now - 40, kind='choose', tokens=12, repository='a/b', number=None), dict(at=now - 30, kind='choose', tokens=None)]
    (tmp_path / owner_multi.LEDGER).write_text('cut off\n' + '\n'.join(map(json.dumps, rows)) + '\n')
    assert owner_multi.activity(tmp_path, now) == dict(
        kinds=[dict(kind='solve', turns=1, tokens=90), dict(kind='choose', turns=2, tokens=12)],
        last=dict(kind='solve', repository='a/b', number=7, at=now - 50))


def test_chat_slows_only_when_the_account_is_mostly_used(tmp_path, monkeypatch):
    day = 20_000 * 86400
    def set_used(used, resets=day + 90000):
        (tmp_path / 'account.json').write_text(json.dumps(dict(windows=[dict(usedPercent=used, resetsAt=resets)])))
    def talked(n):
        (tmp_path / owner_multi.LEDGER).write_text('\n'.join(
            [json.dumps(dict(at=day - 60, kind='talk', tokens=1))] * 9
            + [json.dumps(dict(at=day + 1, kind='solve', tokens=1))] * 9
            + [json.dumps(dict(at=day + 2, kind='talk', tokens=1))] * n))
    monkeypatch.setenv('CENTURION_CHAT_LIMIT', '15')
    monkeypatch.setenv('CENTURION_CHAT_SLOW_AT', '80')
    talked(99)
    assert w.may_talk(tmp_path, day + 10)
    set_used(79)
    assert w.may_talk(tmp_path, day + 10)
    set_used(95, day)
    assert w.may_talk(tmp_path, day + 10)
    set_used(80)
    assert not w.may_talk(tmp_path, day + 10)
    talked(1)
    assert not w.may_talk(tmp_path, day + 10)
    assert w.may_talk(tmp_path, day + 43200)
    talked(15)
    assert not w.may_talk(tmp_path, day + 86399)


def test_sent_comments_are_reported_latest_last(tmp_path):
    owner_multi.record(tmp_path, 'talk', 5, 'a/b', 7)
    for n in range(14):
        owner_multi.said(tmp_path, 'aurora', 'a/b', 7, ' 标题 ', '第%d句' % n)
    talks = owner_multi.activity(tmp_path)['talks']
    assert len(talks) == 12 and talks[-1]['text'] == '第13句'
    assert talks[-1].items() >= dict(to='aurora', repository='a/b', number=7, title='标题').items()
