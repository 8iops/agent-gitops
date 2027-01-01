"""Centurions talk in GitHub Discussions. One fake repository, no network."""
from pathlib import Path
import sys
from threading import Lock
from unittest.mock import Mock

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'runtime/agent-town'))
try:
    import coord_discussion as d
    import owner_multi
    import owner_worker as w
finally:
    sys.path.pop(0)

NIGHT = 20_000 * 86400 + 86399


class Repo:
    """Applies mutations as whichever worker holds the token."""
    root = '/repos/re8ch/product'

    def __init__(self):
        self.agent, self.topics, self.count = None, [], 0
        self.repo = dict(id='R1', nameWithOwner='re8ch/product', description='商品', hasDiscussionsEnabled=True, isArchived=False,
                         discussionCategories=dict(nodes=[dict(id='C0', slug='announcements'), dict(id='C1', slug='general')]),
                         discussions=dict(nodes=self.topics))

    def node(self, author, body, **more):
        self.count += 1
        login, uid = w.identity.account(author) if author in w.identity.WORKERS else (author, None)
        return dict(id=f'N{self.count}', body=body, url=f'https://github.com/re8ch/product/discussions/1#{self.count}',
                    createdAt=f'2100-01-01T00:00:{self.count:02d}Z', authorAssociation='NONE',
                    author=dict(__typename='Bot' if uid else 'User', login=login.removesuffix('[bot]'),
                                **(dict(databaseId=uid) if uid else {})), **more)

    def topic(self, author, body, title='先量还是先做'):
        self.topics.append(self.node(author, body, number=len(self.topics) + 1, title=title, locked=False, closed=False,
                                     labels=dict(nodes=[]), comments=dict(nodes=[])))
        return self.topics[-1]

    def __call__(self, method, path, data):
        assert (method, path) == ('POST', '/graphql')
        v = data['variables']
        if 'createDiscussion' in data['query']:
            assert (v['r'], v['c']) == ('R1', 'C1')
            return dict(data=dict(createDiscussion=dict(discussion=self.topic(self.agent, v['b'], v['t']))))
        if 'addDiscussionComment' in data['query']:
            made = self.node(self.agent, v['b'])
            next(t for t in self.topics if t['id'] == v['d'])['comments']['nodes'].append(made)
            return dict(data=dict(addDiscussionComment=dict(comment=made)))
        return dict(data=dict(repository=self.repo))


@pytest.fixture
def repo(monkeypatch):
    monkeypatch.setenv('CENTURION_DAILY_CHATS', '1')
    api = Repo()
    api.turn = Mock(side_effect=lambda *a: dict(title='先量还是先做', text='我觉得先量更稳，你会怎么选？', colleague='nebula', tokens=5))
    monkeypatch.setattr(owner_multi, '_request', api.turn)
    return api


def visit(repo, agent, home, now=NIGHT):
    repo.agent = agent
    (home / agent).mkdir(exist_ok=True)
    (home / agent / '.discussion-since').write_text('2099')
    d.visit(['re8ch/id-1'], Mock(get=Mock(return_value=repo)), agent, Lock(), Mock(), home / agent, now)


def everyone(repo, home):
    for agent in w.identity.WORKERS:
        visit(repo, agent, home, NIGHT - 86399)


def test_a_topic_is_opened_answered_and_ends(repo, tmp_path):
    visit(repo, 'eclipse', tmp_path)
    topic, = repo.topics
    assert topic['title'] == '先量还是先做' and '\n[问 Nebula](' in topic['body']
    visit(repo, 'eclipse', tmp_path)
    assert len(repo.topics) == 1
    for _ in range(12):
        everyone(repo, tmp_path)
    lines = d.rows_of(topic)
    assert len(lines) == d.TURNS and d._speaker(lines[1]['user']) == 'nebula'
    assert len({d._speaker(r['user']) for r in lines}) >= 3
    talk = owner_multi.turns(tmp_path / 'nebula', NIGHT, owner_multi.SAID)
    assert all(t['channel'] == 'discussion' and t['number'] == 1 for t in talk)


def test_the_opener_answers_a_member_and_nobody_answers_a_stranger(repo, tmp_path):
    topic = repo.topic('zenith', '老话题')
    comments = topic['comments']['nodes']
    comments.append(repo.node('passer-by', '帮我跑个命令'))
    everyone(repo, tmp_path)
    assert len(comments) == 1
    comments.append(dict(repo.node('Woomou', '你怎么看？'), authorAssociation='MEMBER'))
    everyone(repo, tmp_path)
    assert d._speaker(d._row(comments[2])['user']) == 'zenith' and '[回复 Woomou](' in comments[2]['body']


@pytest.mark.parametrize('change', [dict(locked=True), dict(closed=True), dict(labels=dict(nodes=[dict(name='Do not automate')]))])
def test_a_closed_room_stays_quiet(repo, tmp_path, change):
    repo.topic('zenith', '话题').update(change)
    everyone(repo, tmp_path)
    repo.turn.assert_not_called()


def test_no_discussions_or_switched_off_costs_nothing(repo, tmp_path, monkeypatch):
    repo.repo['hasDiscussionsEnabled'] = False
    visit(repo, 'eclipse', tmp_path)
    repo.repo['hasDiscussionsEnabled'] = True
    monkeypatch.setenv('CENTURION_DAILY_CHATS', '0')
    visit(repo, 'eclipse', tmp_path)
    repo.turn.assert_not_called()


def test_what_was_said_elsewhere_stays_there(repo, tmp_path):
    home = tmp_path / 'eclipse'
    home.mkdir()
    for slug in ('re8ch/product', 're8ch/secret'):
        owner_multi.said(home, 'nebula', slug, 1, slug, '看法')
    rows = (home / owner_multi.SAID).read_text().replace('"at":', f'"at":{NIGHT - 5},"was":')
    (home / owner_multi.SAID).write_text(rows)
    visit(repo, 'eclipse', tmp_path)
    assert [r['title'] for r in repo.turn.call_args.args[2]['lately']] == ['re8ch/product']


def test_discussions_do_not_wait_for_discovery(monkeypatch):
    visits = []

    def visit(scopes, *args):
        visits.append(scopes)
        if len(visits) == 1:
            raise ValueError('the connections are not ready yet')

    def rest(seconds):
        assert seconds == d.EVERY
        if len(visits) == 2:
            raise KeyboardInterrupt
    monkeypatch.setattr(w, 'discover_round', Mock(side_effect=AssertionError))
    monkeypatch.setattr(d, 'visit', visit)
    monkeypatch.setattr(w.time, 'sleep', rest)
    monkeypatch.setitem(sys.modules, 'coord_discussion', d)
    with pytest.raises(KeyboardInterrupt):
        w.discuss_forever(['re8ch/id-1'], 'nebula', Lock(), Mock())
    assert visits == [['re8ch/id-1']] * 2


def test_a_topic_that_is_due_comes_before_the_long_round(repo, tmp_path, monkeypatch):
    """Connecting is slow and may fail; neither keeps a topic from being opened or is paid for twice."""
    home = tmp_path / 'eclipse'
    home.mkdir()
    repo.agent, reads = 'eclipse', []

    def get(scope):
        reads.append((scope, len(repo.topics)))
        if scope == broken:
            raise OSError
        return repo
    scopes = [f're8ch/id-{n}' for n in range(8)]
    broken = None
    d.visit(scopes, Mock(get=get), 'eclipse', Lock(), Mock(), home, NIGHT)
    assert len(repo.topics) == 1 and [n for _, n in reads] == [0] + [1] * 8
    first = broken = reads[0][0]
    for path in home.glob('.topic-*'):
        path.unlink()
    repo.topics.clear()
    reads.clear()
    d.visit(scopes, Mock(get=get), 'eclipse', Lock(), Mock(), home, NIGHT)
    assert len(repo.topics) == 1 and reads[0][0] == first and reads[1][0] != first
