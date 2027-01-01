"""A workflow that keeps failing becomes one Issue, and only later runs close or reopen it."""
from pathlib import Path
import re
import sys
from unittest.mock import Mock

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'runtime/agent-town'))
try:
    import coord_recur as c
    import owner_worker as w
finally:
    sys.path.pop(0)

NOW = c._seconds('2027-01-10T00:00:00Z')


class Repo:
    root = '/repos/re8ch/product'

    def __init__(self):
        self.runs, self.issues, self.notes = [], [], []

    def add(self, results, day, workflow=7, name='Route event'):
        for letter in results:
            n = len(self.runs) + 1
            self.runs.append(dict(id=n, workflow_id=workflow, name=name, path='.github/workflows/route.yml',
                                  created_at=f'2027-01-{day:02d}T{n // 60:02d}:{n % 60:02d}:00Z',
                                  conclusion=dict(f='failure', s='success', x='skipped', t='timed_out')[letter]))

    def __call__(self, method, path, data):
        path, _, query = path.removeprefix(self.root).partition('?')
        if method == 'GET' and path.endswith('/jobs'):
            return dict(jobs=[dict(name='route', conclusion='failure',
                                   steps=[dict(name='Notify @all [x](https://evil)', conclusion='failure')])])
        if method == 'GET' and path.endswith('/runs'):
            one = re.match(r'/actions/workflows/(\d+)', path)
            return dict(workflow_runs=[r for r in reversed(self.runs) if not one or r['workflow_id'] == int(one[1])][:int(query[-3:].strip('e='))])
        if (method, path) == ('GET', '/issues'):
            return self.issues
        if (method, path) == ('POST', '/issues'):
            self.issues.append(dict(number=len(self.issues) + 1, state='open', created_at='2027-01-10T00:00:00Z', closed_at=None, **data))
            return self.issues[-1]
        issue = self.issues[int(path.split('/')[2]) - 1]
        if method == 'PATCH':
            issue.update(data, closed_at='2027-01-12T00:00:00Z' if data['state'] == 'closed' else None)
        else:
            self.notes.append(data['body'])
        return issue


@pytest.fixture
def api():
    return Repo()


def test_one_issue_with_evidence(api):
    api.add('sffxffffsf', 9)
    assert c.check(api, NOW) == [('found', 1)]
    assert c.check(api, NOW + 2 * c.DAY) == []
    issue = api.issues[0]
    assert issue['title'] == '反复失败：Route event' and issue['labels'] == [c.LABEL]
    assert '最近 9 次运行里失败了 7 次' in issue['body'] and '/actions/runs/10)' in issue['body']
    assert '@all' not in issue['body'] and 'evil' not in issue['body']


@pytest.mark.parametrize('results', ['ffff', 'ffffffs', 'ssssssssff', 'xxxxxxx', 'ssssssf'])
def test_not_a_pattern(api, results):
    api.add(results, 9)
    assert c.check(api, NOW) == []


def test_old_failures_are_left_alone(api):
    api.add('ffffff', 2)
    assert c.check(api, NOW) == []


def test_one_new_issue_a_day(api):
    api.add('ffffff', 9)
    api.add('fffffff', 9, 8, 'Other')
    assert c.check(api, NOW) == [('found', 1)] and '8 ' in api.issues[0]['body'].split('\n')[0]
    assert c.check(api, NOW + 3600) == []
    assert c.check(api, NOW + c.DAY) == [('found', 2)]


def test_runs_judge_the_fix(api):
    api.add('ffffff', 9)
    c.check(api, NOW)
    api.add('ssssfssss', 11)
    assert c.check(api, NOW) == [], 'four successes in a row are not enough'
    api.add('s', 11)
    assert c.check(api, NOW) == [('solved', 1)] and api.issues[0]['state'] == 'closed'
    api.add('ff', 13)
    assert c.check(api, NOW) == []
    api.add('f', 13)
    assert c.check(api, NOW) == [('returned', 1)] and api.issues[0]['state'] == 'open'
    assert len(api.notes) == 2


def test_silence_and_earlier_successes_do_not_solve(api):
    api.add('ffffff', 9)
    c.check(api, NOW)
    assert c.check(api, NOW + 9 * c.DAY) == []
    api.add('sssss', 9)
    assert c.check(api, NOW) == []


def test_a_claim_to_be_fixed_is_checked_and_not_planned_is_final(api):
    api.add('ffffff', 9)
    c.check(api, NOW)
    api.issues[0].update(state='closed', state_reason='completed', closed_at='2027-01-10T01:00:00Z')
    api.add('fff', 11)
    assert c.check(api, NOW) == [('returned', 1)]
    api.issues[0].update(state='closed', state_reason='not_planned', closed_at='2027-01-10T01:00:00Z')
    assert c.check(api, NOW + 5 * c.DAY) == []


def test_only_the_scout_looks_and_one_error_stops_no_other(api, monkeypatch):
    monkeypatch.setattr(w, 'scout', lambda scope: 'luna' if scope == 'other' else 'nebula')
    seen = Mock(side_effect=[RuntimeError, []])
    monkeypatch.setattr(c, 'check', seen)
    monkeypatch.setitem(sys.modules, 'owner_worker', w)
    sessions = Mock()
    c.visit(['a', 'other', 'b'], sessions, 'nebula')
    assert seen.call_count == 2
    sessions.drop.assert_called_once_with('a')
