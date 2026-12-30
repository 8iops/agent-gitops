from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock
import base64
import sys
import threading

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'runtime/agent-town'))
try:
    import owner_worker as worker
    import coord_scopes
    import coord_follow
    import owner_wake
finally:
    sys.path.pop(0)


def installations():
    return [dict(repository=f"org{i}/Example", scope=f"org{i}/id-{i}", permissions={"issues": "write"})
            for i in range(1, 4)]


def test_all_authorized_products_take_the_lead_without_expanding_scope(monkeypatch):
    monkeypatch.setattr(coord_scopes, "installed", installations)
    products = {r["scope"] for r in installations()}
    starts = set()
    for agent in worker.identity.WORKERS:
        turns = worker.scope_rounds(agent)
        rounds = [next(turns) for _ in products]
        for scopes in rounds:
            assert set(scopes) == products and len(scopes) == len(products)
        assert {s[0] for s in rounds} == products
        starts.add(rounds[0][0])
        assert next(turns) == rounds[0]
    assert starts == products
    with pytest.raises(worker.edits.Rejected):
        next(worker.scope_rounds("unknown"))


def test_hot_refresh_replaces_stale_access_and_pauses_on_broker_failure(monkeypatch):
    rows = installations()
    monkeypatch.setattr(coord_scopes, 'installed', Mock(side_effect=[rows, rows[1:], TimeoutError(), rows]))
    now = [0]
    monkeypatch.setattr(worker, 'time', SimpleNamespace(monotonic=lambda: now[0]))
    turns = worker.scope_rounds("eclipse")
    assert len(next(turns)) == 3
    assert worker.edits.scope_for("ORG1/example") == "org1/id-1"
    now[0] += 310
    assert len(next(turns)) == 2
    assert worker.edits.scope_for("ORG1/example") is None
    now[0] += 310
    assert next(turns) == []
    assert not worker.edits.PRODUCTS
    assert len(next(turns)) == 3


def test_invalid_or_ambiguous_scope_rejected():
    row = installations()[0]
    for rows in [[row, row], [dict(row, repository='another/project')],
                 [dict(row, permissions=dict(issues='read'))], [dict(row, scope='org1/id-0')]]:
        with pytest.raises(worker.edits.Rejected):
            coord_scopes.catalog(rows)


def test_selected_portfolio_triggers_request_without_self_grant(tmp_path, monkeypatch):
    import json
    name = "another/product"
    (tmp_path / ".portfolio-selected.json").write_text(json.dumps([name]))
    lookup = Mock(return_value=dict(nameWithOwner=name, databaseId=71, defaultBranchRef=dict(name="main"), isArchived=False,
                                    isDisabled=False, isFork=False, issues=dict(nodes=[dict(number=1)]),
                                    object=dict(oid='a'*40, text='fixture')))
    monkeypatch.setattr(owner_wake, "workflow_pin", lambda *args:'a'*40)
    monkeypatch.setattr(coord_follow, "get", lambda *args:dict(protected=True))
    coord_follow.follow(tmp_path, 'zenith', lookup, threading.Lock(), Mock())
    assert lookup.call_count == 1
    dest, = (tmp_path / '.grant-requests').glob('*.json')
    assert json.loads(dest.read_bytes()) == dict(repository=name, id=71, agent='zenith',
                                                workflow='a'*40, issue=1, reason='installation')
    assert worker.edits.scope_for(name) is None
    assert not worker.edits.permitted("another/id-71", "src/api/application.ts")
    worker.edits.register("another/id-71", name)
    assert worker.edits.permitted("another/id-71", "src/api/application.ts")
    assert worker.edits.permitted("another/id-71", "src/api/application.test.ts")
    assert not worker.edits.permitted("another/id-71", "src/../application.ts")


def test_paging_reaches_tail_and_rejects_cycles():
    rows = [dict(id=n) for n in range(1001)]
    pages = [rows[n:n+100] for n in range(0, len(rows), 100)]
    api = Mock(side_effect=pages)
    route = '/repos/o/r/issues?state=open'
    assert list(worker.pages(api, route)) == rows
    api.assert_called_with('GET', route + '&per_page=100&page=11', None)
    api = Mock(return_value=pages[0])
    with pytest.raises(worker.edits.Rejected):
        list(worker.pages(api, route))
    assert api.call_count == 2


def test_matching_refs_are_not_truncated_or_refetched():
    rows = [dict(ref='refs/heads/8i-claims/issue-' + str(n)) for n in range(101)]
    api = Mock(return_value=rows)
    route = '/repos/o/r/git/matching-refs/heads/8i-claims/'
    assert list(worker.pages(api, route)) == rows
    api.assert_called_once_with('GET', route, None)


def test_run_checks_every_active_queue_before_choosing_and_isolates_failure(monkeypatch):
    class EndRound(Exception):
        pass

    monkeypatch.setattr(coord_scopes, 'installed', installations)
    monkeypatch.setattr(coord_scopes, 'trusted', lambda *a: True)
    agent = 'eclipse'
    first, middle, last = next(worker.scope_rounds(agent))
    events = []

    def connect(scope):
        def call(method, path, data):
            assert method == 'GET'
            if '/issues?' in path:
                events.append(('poll', scope))
                if scope == middle:
                    raise TimeoutError()
                return [{'number': 42}] if scope == last else []
            assert path.endswith('/.github/workflows/owner-dispatch.yml')
            return {'content': base64.b64encode(worker.INTEREST.encode()).decode()}
        call.scope = scope
        call.root = '/repos/' + scope
        return call

    def process(api, issue, *args):
        events.append(('process', api.scope))

    def discover(api, *args):
        events.append(('discover', api.scope))

    monkeypatch.setenv('AGENT_TOWN_AGENT_REF', 'centurion-' + agent)
    monkeypatch.setitem(sys.modules, 'coord_portfolio', SimpleNamespace(start=Mock()))
    monkeypatch.setitem(sys.modules, 'owner_peer', SimpleNamespace(process=process))
    monkeypatch.setattr(worker, 'connect', connect)
    monkeypatch.setattr(worker, 'discover', discover)
    monkeypatch.setattr(worker, 'time', SimpleNamespace(monotonic=lambda: 0, sleep=Mock(side_effect=EndRound)))
    with pytest.raises(EndRound):
        worker.run(threading.Lock(), lambda: None)
    assert events == [('poll', first), ('poll', middle), ('poll', last),
                      ('process', last), ('discover', first), ('discover', last)]


def test_dispatch_requires_valid_workflow_and_invalidates_on_change(monkeypatch, tmp_path):
    check = Mock(return_value='a'*40)
    monkeypatch.setitem(sys.modules, 'owner_wake', SimpleNamespace(workflow_pin=check))
    def api(*args):
        return next(rows)
    api.scope = 're8ch/id-1386797500'
    api.agent = 'zenith'
    api.root = '/repos/re8ch/user-hub'
    rows = iter([dict(sha='a'*40), dict(sha='a'*40), dict(sha='b'*40)])
    assert coord_scopes.trusted(api, tmp_path)
    assert coord_scopes.trusted(api, tmp_path)
    assert check.call_count == 1
    check.side_effect = ValueError()
    assert not coord_scopes.trusted(api, tmp_path)
    assert check.call_count == 2
    assert len(list((tmp_path / '.grant-requests').glob('*.json'))) == 1


def test_private_followup_no_spam_rechecks_after_selection_changes(tmp_path, monkeypatch):
    import json
    import owner_peer
    name = "another/product"
    choice = tmp_path / ".portfolio-selected.json"
    choice.write_text(json.dumps([name]))
    repo = dict(nameWithOwner=name, databaseId=71, defaultBranchRef=dict(name="main"), isArchived=False, isDisabled=False,
                isFork=False, issues=dict(nodes=[dict(number=3)]), object=None)
    lookup = Mock(return_value=repo)
    monkeypatch.setenv('AGENT_MAIL_CLI', '/fixture')
    send = Mock(return_value="delivered")
    monkeypatch.setattr(owner_peer, '_send_note', send)
    decide = Mock(return_value=dict(items=[0],tokens=8))
    monkeypatch.setattr(coord_follow.model, '_request', decide)
    def run():
        coord_follow.follow(tmp_path, 'zenith', lookup, threading.Lock(), Mock())
    run()
    path, = (tmp_path / '.grant-requests').glob('*.json')
    assert json.loads(path.read_bytes())['reason'] == 'workflow'
    choice.write_text('[]')
    run()
    assert send.call_count == decide.call_count == 1
    assert send.call_args.args[2] == 'https://github.com/another/product/issues/3'
    repo["object"] = dict(oid='b'*40, text='new workflow')
    monkeypatch.setattr(owner_wake, 'workflow_pin', lambda *args:"b"*40)
    monkeypatch.setattr(coord_follow, "get", lambda *args:dict(protected=True))
    run()
    assert json.loads(path.read_bytes())['reason'] == 'installation'
    worker.edits.register('another/id-71', name)
    monkeypatch.setattr(coord_follow, 'runner_blocked', Mock(side_effect=[True, None, False]))
    run()
    assert json.loads(path.read_bytes())['reason'] == 'runner'
    assert send.call_count == 2
    run()
    assert path.is_file()
    run()
    assert not path.exists()


def test_notification_can_noop(tmp_path, monkeypatch):
    import owner_peer
    send = Mock()
    monkeypatch.setattr(owner_peer, '_send_note', send)
    monkeypatch.setattr(coord_follow.model, '_request', Mock(return_value=dict(items=[],tokens=8)))
    coord_follow.notify(tmp_path, [("opaque",dict(reason="protection",repository="org/repo"))],
                        "/cli", threading.Lock(), Mock())
    assert (tmp_path / ".notice-opaque").is_file()
    send.assert_not_called()


@pytest.mark.parametrize("runner,expected", [("hosted",False), (None,True)])
def test_failed_regression_is_not_a_missing_runner(monkeypatch, runner, expected):
    run = dict(id=23,repository=dict(id=71),path='.github/workflows/owner-dispatch.yml',
               head_branch='main',status='completed',conclusion='failure')
    job = dict(run_id=23,name='test',runner_name=runner,conclusion='failure',steps=[])
    monkeypatch.setattr(coord_follow, "get", Mock(side_effect=[dict(workflow_runs=[run]),
                                                            dict(jobs=[job], total_count=1)]))
    assert coord_follow.runner_blocked('another/project',71) is expected
