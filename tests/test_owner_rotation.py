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
finally:
    sys.path.pop(0)


def test_all_authorized_products_take_the_lead_without_expanding_scope():
    starts = set()
    for agent in worker.identity.WORKERS:
        control = agent in ('zenith', 'solaris')
        products = set(worker.edits.PRODUCTS)
        if not control:
            products.remove('re8ch/id-1482162258')
        turns = worker.scope_rounds(agent)
        rounds = [next(turns) for _ in products]
        for scopes in rounds:
            assert set(scopes) == products | ({worker.edits.REPO} if control else set())
            assert len(scopes) == len(set(scopes))
        assert {s[0] for s in rounds} == products
        starts.add(rounds[0][0])
        assert next(turns) == rounds[0]
    assert starts == set(worker.edits.PRODUCTS)
    with pytest.raises(worker.edits.Rejected):
        next(worker.scope_rounds("unknown"))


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
