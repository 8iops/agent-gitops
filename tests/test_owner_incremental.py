"""Selection context, revalidation and no-op billing. No credentials or network."""
import hashlib
import json
from pathlib import Path
from threading import Lock
from unittest.mock import Mock

import pytest


@pytest.fixture
def repo(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / 'runtime/agent-town'))
    import owner_worker as w
    import owner_multi as model

    def issue(n):
        return dict(number=n, locked=False, title=f'Repair {n}', body='description ' * 300,
                    labels=[], assignees=[], state='open', comments=1, updated_at='current',
                    user=dict(login='owner'), html_url=f'https://github.com/re8ch/product/issues/{n}')

    class Repo:
        root = '/repos/re8ch/product'
        scope = 're8ch/id-1386797500'
        items = [issue(1), issue(2)]
        comments = {n: [dict(id=n, user=dict(type='User', login='owner'), body=f'note {n}')] for n in (1, 2)}
        reads = []
        changes = []
        claims = []
        commit = None
        turn = Mock(return_value=dict(issue=0, tokens=4, reason='Nothing actionable'))

        def __call__(self, method, route, data):
            assert method == 'GET'
            if 'matching-refs' in route:
                return self.claims
            if '/git/commits/' in route:
                return self.commit
            if '/issues/comments?' in route:
                return self.changes
            if '/comments?' in route:
                n = int(route.split('/')[-2])
                self.reads.append(n)
                return self.comments[n]
            assert '/issues?state=open' in route
            return self.items

        def poll(self, agent='zenith'):
            w.discover(self, agent, Lock(), lambda: None, tmp_path)

    db = Repo()
    monkeypatch.setattr(w, 'covered', lambda api, items: set())
    monkeypatch.setattr(model, '_request', db.turn)
    return db


def test_noop_survives_restart_and_only_changed_text_is_resent(repo):
    repo.poll()
    first = repo.turn.call_args.args[2]
    repo.poll()
    assert repo.reads == [1, 2]
    assert repo.turn.call_count == 1
    repo.comments[2] = [dict(repo.comments[2][0], body='clarification')]
    repo.changes = [dict(id=21, issue_url='https://api.github.com/repos/re8ch/product/issues/2')]
    repo.poll()
    assert repo.reads == [1, 2, 2]
    assert repo.turn.call_count == 2
    delta = repo.turn.call_args.args[2]
    assert delta['board'][0] == dict(number=1, title='Repair 1', available=True, unchanged=True)
    assert delta['board'][1]['messages'][0]['text'] == 'clarification'
    assert len(json.dumps(delta)) < len(json.dumps(first))
    del repo._selection
    repo.poll()
    assert repo.turn.call_count == 2


def test_peer_progress_does_not_rebill_noop_or_starve_another_agent(repo):
    import owner_worker as w
    repo.poll()
    login, uid = w.identity.account('solaris')
    who = dict(type='Bot', login=login, id=uid)
    issue = repo.items[0]
    task = hashlib.sha256((issue['title'] + '\n\n' + issue['body']).encode()).hexdigest()
    for prefix in ('8i-multi-v1\n', w.INTEREST):
        issue['comments'] += 1
        repo.comments[1].append(dict(user=who, id=10+issue['comments'],
                                     body=prefix+json.dumps(dict(issue=1, task=task, agent='solaris'))))
        repo.poll()
    assert repo.turn.call_count == 1
    repo.poll('eclipse')
    assert repo.turn.call_count == 2
    assert [x['number'] for x in repo.turn.call_args.args[2]['board']] == [2]


def test_only_live_claim_blocks_repository_not_a_leftover_label(repo):
    repo.items[0]['labels'] = [dict(name='agent:working')]
    repo.claims = [dict(ref='refs/heads/8i-claims/issue-1', object=dict(sha='a'*40))]
    repo.commit = dict(sha='a'*40, message='8i owner queue v1\n' + json.dumps(
        dict(state='unconfirmed', expires=2999999999)))
    repo.poll()
    repo.turn.assert_not_called()
    repo.claims.clear()
    repo.poll()
    assert repo.turn.call_count == 1
    assert [x['number'] for x in repo.turn.call_args.args[2]['board']] == [2]


def test_reports_only_decisions_and_wait_transitions(repo, capsys):
    repo.poll()
    repo.poll()
    repo.poll()
    lines = capsys.readouterr().out.splitlines()
    events = [json.loads(s) for s in lines if s.startswith('{')]
    assert [e['outcome'] for e in events] == ['no_op', 'unchanged']
    assert events[0]['tokens'] == 4 and events[0]['input_bytes'] > 0
    assert 'tokens' not in events[1] and events[1]['reused'] == 2
    assert 'description' not in str(events)
    repo.items = []
    repo.poll()
    repo.poll()
    assert capsys.readouterr().out.count('no_candidates') == 1
