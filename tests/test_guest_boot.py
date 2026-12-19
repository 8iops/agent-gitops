import hashlib
import base64
import json
import importlib.util
from pathlib import Path
import sys
from types import SimpleNamespace

import pytest

spec = importlib.util.spec_from_file_location('guest_boot', Path(__file__).resolve().parents[1] / 'runtime/agent-town/guest_launcher.py')
guest = importlib.util.module_from_spec(spec)
spec.loader.exec_module(guest)
session_id = '00000000-1111-2222-3333-444444444444'
grant = 'a' * 8 + '-bbbb-cccc-dddd-' + 'e' * 12


@pytest.fixture
def scope(monkeypatch, tmp_path):
    value = dict(agentRef='town-test-host', userId='owner', runtimeUID='runtime', model='model', cutoff='future')
    monkeypatch.setattr(guest, 'ROOT', tmp_path)
    monkeypatch.setattr(guest, 'configuration', lambda: dict(value))
    monkeypatch.setattr(guest.os, 'environ', {})
    monkeypatch.setitem(sys.modules, 'controlled_endpoint', SimpleNamespace(lease=lambda *_: None, MODEL_HOST='', TOOLS_HOST=''))
    payload = base64.urlsafe_b64encode(json.dumps({'session_id': session_id}).encode()).decode()
    monkeypatch.setitem(sys.modules, 'mcp_proxy', SimpleNamespace(sealed_session=lambda: ('x.' + payload + '.y',)))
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


def test_heartbeat_binding_and_failure(scope, tmp_path, monkeypatch):
    monkeypatch.setattr(guest, 'app_ready', lambda: True)
    path = tmp_path / 'runtime-launcher-status.json'
    children = {'isolated_runtime.py': SimpleNamespace(pid=1, poll=lambda: None)}
    for sequence in (1, 2):
        assert guest.observe(scope, children, 'boot', sequence)
        assert json.loads(path.read_text())['heartbeat'] == {
            'launchId': 'boot', 'sequence': sequence,
            'sessionIdSHA256': hashlib.sha256(session_id.encode()).hexdigest(),
            'grantSHA256': hashlib.sha256(grant.encode()).hexdigest()}
        assert session_id not in path.read_text() and grant not in path.read_text()
    monkeypatch.setattr(guest, 'app_ready', lambda: False)
    assert not guest.observe(scope, children, 'boot', 3)
    assert json.loads(path.read_text())['heartbeat'] is None
    monkeypatch.setattr(guest, 'app_ready', lambda: True)
    children['isolated_runtime.py'].poll = lambda: 1
    guest.observe(scope, children, 'boot', 4)
    assert json.loads(path.read_text())['heartbeat'] is None


def test_probe_cannot_span_rotation(scope, monkeypatch):
    bindings = iter([guest.admission(scope), None])
    monkeypatch.setattr(guest, 'admission', lambda _: next(bindings))
    monkeypatch.setattr(guest, 'app_ready', lambda: True)
    with pytest.raises(ValueError, match='session changed'):
        guest.observe(scope, {}, 'boot', 1)
    assert guest.session_binding(('x.e30.y',), grant) is None


def test_managed_admin_admission(scope, tmp_path, monkeypatch):
    import json
    now = guest.dt.datetime.now(guest.dt.timezone.utc)
    end = (now + guest.dt.timedelta(hours=1)).isoformat()
    profile = dict(authorizationId=grant, version=1, providerSandboxId='sandbox',
                   grantExpiresAt=end, runtimeGeneration='2', planHash='a' * 64)
    scope.update(agentRef='centurion-test', cutoff=end, managedAdmin=profile)
    fence = dict(authorizationId=grant, version=1, providerSandboxId='sandbox',
                 userId='owner', runtimeUID='runtime', custodyRef='credential://agent-session/runtime')
    sealed = dict(managedScope=fence, managedRuntimeGeneration='2', planHash='a' * 64, expiresAt=end)
    path = tmp_path / 'session.json'
    monkeypatch.setattr(guest, 'private', lambda p: None)
    path.write_text(json.dumps(sealed))
    guest.admission(scope)
    for field, other in [('version', True), ('authorizationId', 'other'), ('providerSandboxId', 'other'),
                         ('userId', 'other'), ('runtimeUID', 'other'), ('custodyRef', 'other')]:
        path.write_text(json.dumps(dict(sealed, managedScope=dict(fence, **{field: other}))))
        with pytest.raises(ValueError):
            guest.admission(scope)
    for change in [dict(managedRuntimeGeneration='3'), dict(planHash='b' * 64),
                   dict(expiresAt=now.isoformat()), dict(managedScope=None)]:
        path.write_text(json.dumps(dict(sealed, **change)))
        with pytest.raises(ValueError):
            guest.admission(scope)
    path.write_text(json.dumps(sealed))
    with pytest.raises(ValueError):
        guest.admin_admission(scope, 'other')
    with pytest.raises(ValueError):
        guest.admin_profile(dict(scope, tenantOnly=True))
    profile['grantExpiresAt'] = now.isoformat()
    with pytest.raises(ValueError):
        guest.admission(scope)


def test_admin_boot_rejects_unbound_profile(scope, monkeypatch):
    monkeypatch.setattr(guest.sys, 'argv', ['launcher', '--boot-admin'])
    monkeypatch.setattr(guest.os, 'geteuid', lambda: 0)
    for agent in ('town-test-host', 'centurion-test'):
        scope.update(agentRef=agent)
        with pytest.raises(ValueError, match='administrator profile'):
            guest.main()
