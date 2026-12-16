import hashlib
import importlib.util
from pathlib import Path
import sys
from types import SimpleNamespace

import pytest

spec = importlib.util.spec_from_file_location('guest_boot', Path(__file__).resolve().parents[1] / 'runtime/agent-town/guest_launcher.py')
guest = importlib.util.module_from_spec(spec)
spec.loader.exec_module(guest)
grant = 'a' * 8 + '-bbbb-cccc-dddd-' + 'e' * 12


@pytest.fixture
def scope(monkeypatch, tmp_path):
    value = dict(agentRef='town-test-host', userId='owner', runtimeUID='runtime', model='model', cutoff='future')
    monkeypatch.setattr(guest, 'ROOT', tmp_path)
    monkeypatch.setattr(guest, 'configuration', lambda: dict(value))
    monkeypatch.setattr(guest.os, 'environ', {})
    monkeypatch.setitem(sys.modules, 'controlled_endpoint', SimpleNamespace(lease=lambda *_: None, MODEL_HOST='', TOOLS_HOST=''))
    monkeypatch.setitem(sys.modules, 'mcp_proxy', SimpleNamespace(sealed_session=lambda: None))
    monkeypatch.setitem(sys.modules, 'model_relay', SimpleNamespace(credential=lambda: (None, None, grant)))
    return value


def test_rotation_and_revocation(scope, tmp_path):
    guest.admission(scope)
    for name in ('session.managed-pending', 'managed-session.lock',
                 'managed-revoked-' + hashlib.sha256(grant.encode()).hexdigest()):
        marker = tmp_path / name
        marker.touch()
        with pytest.raises(ValueError):
            guest.admission(scope)
        marker.unlink()
        guest.admission(scope)
    with pytest.raises(ValueError):
        guest.admission(dict(scope, userId='other'))


def test_boot_waits_without_starting_children(scope, monkeypatch, tmp_path):
    monkeypatch.setattr(guest.sys, 'argv', ['launcher', '--boot'])
    monkeypatch.setattr(guest.os, 'geteuid', lambda: 0)
    monkeypatch.setattr(guest.signal, 'signal', lambda *_: None)
    with (tmp_path / 'lock').open('w') as lock:
        monkeypatch.setattr(guest, 'launcher_lock', lambda _: lock.fileno())
        monkeypatch.setattr(guest, 'STOP', False)
        monkeypatch.setattr(guest.time, 'sleep', lambda _: setattr(guest, 'STOP', True))
        states = []
        monkeypatch.setattr(guest, 'snapshot', lambda _, state, children: states.append(state))
        monkeypatch.setattr(guest.subprocess, 'Popen', lambda *a, **kw: pytest.fail('unauthorized child'))
        (tmp_path / 'managed-session.lock').touch()
        guest.main()
        assert states == ['waiting-for-owned-custody', 'stopped']


def test_boot_denies_admin_profile(scope, monkeypatch):
    scope.update(agentRef='centurion-eclipse')
    monkeypatch.setattr(guest.sys, 'argv', ['launcher', '--boot'])
    monkeypatch.setattr(guest.os, 'geteuid', lambda: 0)
    with pytest.raises(ValueError, match='tenant-only'):
        guest.main()
