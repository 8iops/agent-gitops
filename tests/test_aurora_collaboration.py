import importlib.util
import os
from pathlib import Path
from unittest.mock import Mock, patch

import pytest


def load(name):
    path = Path(__file__).resolve().parents[1] / name
    spec = importlib.util.spec_from_file_location(path.stem, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


bench = load('operations/agent-runtime/collaboration.py')
guest = load('runtime/agent-town/guest_launcher.py')


def observations():
    for index, (case, (observer, action, result)) in enumerate(bench.CASES.items()):
        for offset, (role, fact) in enumerate([('agent', action), (observer, result)]):
            yield dict(run='trial', subject='candidate', case=case, role=role, fact=fact,
                       correlation=f'{index:064x}', receipt=f'{2*index+offset:064x}',
                       coveredSeconds=86400, lost=0, duplicateEffects=0, idleTurns=0,
                       unauthorized=0)


def score(rows):
    return bench.score('trial', 'candidate', rows)


def test_pairing():
    rows = list(observations())
    assert set(score(rows).values()) == {'matched'}
    assert set(score([]).values()) == {'missing'}
    assert score(rows[1:])['gateway'] == 'missing'
    rows[0]['correlation'] = 'a'*64
    assert score(rows)['gateway'] == 'failed'
    rows[2]['fact'] = 'read-only'
    assert score(rows)['mail'] == 'failed'


@pytest.mark.parametrize('bad', [dict(subject='another'), dict(run='other'),
                                 dict(receipt='invalid'), dict(role='owner')])
def test_refuse_invalid_observations(bad):
    rows = list(observations())
    with pytest.raises(ValueError):
        score(rows + rows[:1])
    rows[0].update(bad)
    with pytest.raises(ValueError):
        score(rows)


@pytest.mark.parametrize('field,value', [('coveredSeconds', 86399), ('idleTurns', 1),
                                         ('duplicateEffects', 1), ('lost', 1), ('unauthorized', 1)])
def test_soak(field, value):
    rows = list(observations())
    rows[-1][field] = value
    assert score(rows)['soak'] == 'failed'


def test_reload(tmp_path, monkeypatch):
    monkeypatch.setattr(guest, 'ROOT', tmp_path)
    old = dict(agentRef='one', userId='owner', runtimeUID='guest', model='old')
    new = dict(old, model='new')
    stop = Mock()
    monkeypatch.setattr(guest, 'terminate', stop)
    read = Mock(side_effect=[ValueError(), dict(new, userId='other'), new, new])
    monkeypatch.setattr(guest, 'configuration', read)
    with (tmp_path / 'event-agent.lock').open('w') as lock:
        os.fchmod(lock.fileno(), 0o600)
        guest.fcntl.flock(lock, guest.fcntl.LOCK_EX)
        info = Mock(st_uid=0, st_mode=os.fstat(lock.fileno()).st_mode, st_nlink=1)
        with patch.object(guest.os, 'fstat', return_value=info):
            for _ in range(3):
                assert guest.idle_reload(old, {}) == old
            stop.assert_not_called()
            guest.fcntl.flock(lock, guest.fcntl.LOCK_UN)
            assert guest.idle_reload(old, {}) == new
            stop.assert_called_once()


def test_isolated_challenges(tmp_path):
    peers = load('operations/agent-runtime/collaboration_peers.py')
    start = peers.datetime(2030, 1, 1, tzinfo=peers.timezone.utc)
    run = peers.prepare(tmp_path, start)
    assert peers.prepare(tmp_path, start) != run
    root = tmp_path / run
    assert {p.name for p in root.iterdir()} == {'courier', 'host', 'scout'}
    for role in ('courier', 'host', 'scout'):
        plan = peers.json.loads((root / role / 'round.json').read_text())
        assert plan['subject'] == role
        assert {plan[k] for k in ('subject','correspondent','observer')} == {'courier','host','scout'}
    for seq in range(3):
        event = (root / 'host' / f'{seq}.ics').read_text()
        assert f'UID:{run}@example.invalid' in event
        assert f'SEQUENCE:{seq}' in event
        assert ('STATUS:CANCELLED' in event) == (seq == 2)
    assert run in (root / 'courier' / 'mail.eml').read_text()
    assert run in (root / 'scout' / 'task.json').read_text()


def test_resume_waits_for_lease_without_creating_a_task(monkeypatch):
    monkeypatch.setattr(guest.os, 'geteuid', lambda: 0)
    monkeypatch.setattr(guest.sys, 'argv', ['launcher', '--resume'])
    ensure = Mock(side_effect=[ValueError(), None])
    monkeypatch.setattr(guest, 'ensure', ensure)
    with patch.object(guest.time, 'sleep') as sleep:
        guest.main()
        sleep.assert_called_once_with(5)
    assert ensure.call_count == 2


def test_resume_deadline(monkeypatch):
    monkeypatch.setattr(guest.os, 'geteuid', lambda: 0)
    monkeypatch.setattr(guest.sys, 'argv', ['launcher', '--resume'])
    monkeypatch.setattr(guest, 'ensure', Mock(side_effect=ValueError()))
    with patch.object(guest.time, 'monotonic', side_effect=[0, 121]):
        with pytest.raises(ValueError):
            guest.main()
