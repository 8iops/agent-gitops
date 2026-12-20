import importlib.util
import os
import stat
from types import SimpleNamespace
from pathlib import Path
from unittest.mock import patch

import pytest


def load(name):
    path = Path(__file__).resolve().parents[1] / 'runtime/agent-town' / (name + '.py')
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


guest, proxy, bridge = map(load, ('guest_launcher', 'mcp_proxy', 'bridge'))


def config(name):
    return dict(agentRef=name, runtimeUID='11111111-2222-3333-4444-555555555555',
                userId='aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee',
                model='gpt-5.6-sol', cutoff='2030-01-01T00:00:00Z')


@pytest.mark.parametrize('restricted', [False, True])
@pytest.mark.parametrize('name', ['town-test-courier', 'town-test-host', 'town-test-scout',
                                  'centurion-aurora', 'centurion-pulsar'])
def test_guest_scope(name, restricted):
    cfg = config(name)
    if restricted:
        cfg['tenantOnly'] = True
        if name.startswith('town-test-'):
            with pytest.raises(ValueError):
                guest.validate(cfg)
            return
    directory = SimpleNamespace(st_uid=0, st_mode=stat.S_IFDIR | 0o755)
    installed = SimpleNamespace(st_uid=0, st_mode=stat.S_IFREG | 0o644)
    with patch.object(Path, 'lstat', side_effect=[directory] + [installed] * len(guest.FILES)):
        guest.validate(cfg)
    env = guest.environment(cfg)
    test = name.startswith('town-test-')
    assert env['RE8CH_MCP_ORGANIZATION'] == ('re8ch' if test or restricted else 'admin')
    env['AGENT_TOWN_RE8CH_MCP_URL'] = 'http://127.0.0.1:8766/mcp'
    if test or restricted:
        env['AGENT_TOWN_ISOLATED_GUEST'] = '1'
    with patch.dict(os.environ, env, clear=True), patch.object(os, 'geteuid', return_value=0), patch.object(bridge.subprocess, 'Popen') as launch, \
            patch.object(bridge.AppServer, 'request'), patch.object(bridge.AppServer, 'write'):
        bridge.AppServer()
        args = launch.call_args.args[0]
        assert 'mcp_servers.re8ch_tenant.required=true' in args
        assert ('mcp_servers.github.required=true' in args) == test
        assert ('mcp_servers.github.enabled_tools=["fetch_issue"]' in args) == test
        assert any('re8ch_admin' in a for a in args) == (not test and not restricted)
        if test or restricted:
            os.environ['RE8CH_MCP_ORGANIZATION'] = 'admin'
            with pytest.raises(proxy.BoundaryError, match='binding'):
                proxy.sealed_session()


def test_admin_route_denied_before_forwarding():
    with patch.dict(os.environ, {}, clear=True), \
            patch.object(proxy, 'sealed_session', return_value=('fixture', '', 're8ch')):
        server = proxy.Proxy()
        with patch.object(server.transport, 'open') as send:
            with pytest.raises(proxy.BoundaryError, match='organization'):
                server.request('POST', b'{}', {}, 'admin')
            send.assert_not_called()


@pytest.mark.parametrize('name', ['town-test-admin', 'town-test-host-extra', 'town-test-', 'scout'])
def test_unregistered_test_name(name):
    with pytest.raises(ValueError):
        guest.validate(config(name))


def test_configure_starts_driver_without_event(monkeypatch):
    monkeypatch.setattr(guest.os, 'geteuid', lambda: 0)
    monkeypatch.setattr(guest.sys, 'argv', ['launcher','--configure','--agent-ref','town-test-host'])
    with patch.object(guest,'configure') as configure, patch.object(guest,'ensure') as ensure:
        guest.main()
        configure.assert_called_once_with(['--agent-ref','town-test-host'])
        ensure.assert_called_once_with()


def test_driver_recovery_only_when_idle(monkeypatch):
    old = SimpleNamespace(process=SimpleNamespace(poll=lambda: 1))
    running = SimpleNamespace(process=SimpleNamespace(poll=lambda: None))
    monkeypatch.setattr(bridge,'SERVER',old)
    with patch.object(bridge,'AppServer',return_value=running) as start:
        with bridge.LOCK:
            bridge.recover_idle_server()
        start.assert_not_called()
        bridge.recover_idle_server()
        bridge.recover_idle_server()
        start.assert_called_once_with()
        assert bridge.SERVER is running


@pytest.mark.parametrize('alive', [True, False])
def test_private_http_readiness(alive, monkeypatch):
    import socketserver
    import tempfile
    import threading
    with tempfile.TemporaryDirectory(dir='/tmp') as directory:
        monkeypatch.setattr(guest,'ROOT',Path(directory))
        relay = guest.ROOT / 'relay'
        relay.mkdir()
        path = relay / 'event.sock'
        monkeypatch.setattr(bridge,'app_responding',lambda: alive)
        with socketserver.UnixStreamServer(str(path),bridge.Handler) as server:
            worker = threading.Thread(target=server.handle_request,daemon=True)
            server.timeout = 2
            worker.start()
            info = SimpleNamespace(st_uid=0, st_mode=stat.S_IFSOCK | 0o600)
            with patch.object(Path,'lstat',return_value=info):
                assert guest.app_ready() is alive
            worker.join(3)
            assert not worker.is_alive()


def test_singleton_keeps_lock_during_start(tmp_path, monkeypatch):
    path = tmp_path / 'launcher.lock'
    inherited = []
    def spawn(*args, **kwargs):
        fd, = kwargs['pass_fds']
        assert kwargs['env']['TOWN_LAUNCH_LOCK'] == str(fd)
        inherited.append(os.dup(fd))
    monkeypatch.setattr(guest, 'launcher_lock', lambda: os.open(path,os.O_RDWR | os.O_CREAT,0o600))
    try:
        with patch.object(guest.subprocess,'Popen',side_effect=spawn) as start:
            guest.ensure_singleton()
            guest.ensure_singleton()
            start.assert_called_once()
            os.close(inherited.pop())
            guest.ensure_singleton()
            assert start.call_count == 2
    finally:
        for fd in inherited:
            os.close(fd)


def test_profile_requires_explicit_true_and_inactive_launcher(tmp_path, monkeypatch):
    import fcntl
    cfg = config('centurion-pulsar')
    for value in [False, 1, 'true', None]:
        with pytest.raises(ValueError):
            guest.validate(dict(cfg, tenantOnly=value))
    with patch.object(guest, 'configuration', return_value=dict(cfg, tenantOnly=True)):
        assert guest.idle_reload(cfg, {}) == cfg
    lock = tmp_path / 'lock'
    with lock.open('w') as active:
        fcntl.flock(active, fcntl.LOCK_EX)
        monkeypatch.setattr(guest, 'launcher_lock', lambda: os.open(lock, os.O_RDWR))
        with patch.object(guest, 'validate'), patch.object(guest, 'private'), \
                patch.object(guest, 'save_configuration') as save, pytest.raises(BlockingIOError):
            guest.configure(['--agent-ref', cfg['agentRef'], '--runtime-uid', cfg['runtimeUID'],
                             '--user-id', cfg['userId'], '--model', cfg['model'],
                             '--cutoff', cfg['cutoff'], '--tenant-only'])
        save.assert_not_called()


@pytest.mark.parametrize('reply,expected', [
    ({'id': 2, 'result': {'data': []}}, True),
    ({'id': 2, 'result': {'data': ['private-thread']}}, True),
    ({'id': 2, 'result': {'data': [None]}}, False),
    ({'id': 2, 'error': {'code': -1}}, False),
    ({'id': 1, 'result': {'data': []}}, False),
    ({'id': 2, 'method': 'approval', 'result': {'data': []}}, False),
    (None, False),
])
def test_fresh_rpc_only(monkeypatch, reply, expected):
    import json
    server = bridge.AppServer.__new__(bridge.AppServer)
    server.seq = 1
    server.buffer = b''
    stdin_r, stdin_w = os.pipe()
    stdout_r, stdout_w = os.pipe()
    with os.fdopen(stdin_r, 'rb') as requests, os.fdopen(stdin_w, 'wb') as writer, \
            os.fdopen(stdout_r, 'rb') as reader, os.fdopen(stdout_w, 'wb') as responses:
        server.process = SimpleNamespace(stdin=writer, stdout=reader, poll=lambda: None)
        monkeypatch.setattr(bridge, 'SERVER', server)
        with bridge.LOCK:
            assert not bridge.app_responding()
        assert server.seq == 1
        if reply:
            responses.write(json.dumps(reply).encode() + b'\n')
            responses.flush()
        assert bridge.app_responding() is expected
        assert json.loads(requests.readline()) == dict(jsonrpc='2.0', id=2,
            method='thread/loaded/list', params={'limit': 1})
        assert not bridge.LOCK.locked()


def test_private_snapshot_drops_stale_proof(monkeypatch, tmp_path):
    import json
    monkeypatch.setattr(guest, 'ROOT', tmp_path)
    path = tmp_path / 'runtime-launcher-status.json'
    for state in ['listening', 'starting', 'waiting-for-owned-custody', 'stopped']:
        guest.snapshot(config('town-test-host'), state, {})
        value = json.loads(path.read_text())
        assert value['appServerProof'] == ('thread/loaded/list' if state == 'listening' else None)
        assert value['agentRef'] == 'town-test-host'
        assert stat.S_IMODE(path.stat().st_mode) == 0o600


@pytest.mark.parametrize('respond', [True, False])
def test_busy_probe_uses_turn_reader_without_interrupting(monkeypatch, respond):
    import json
    import queue
    import threading
    import select
    server = bridge.AppServer.__new__(bridge.AppServer)
    server.seq = 1
    server.probes = queue.Queue(maxsize=1)
    server.buffer = b''
    server.messages = []
    stdin_r, stdin_w = os.pipe()
    stdout_r, stdout_w = os.pipe()
    with os.fdopen(stdin_r, 'rb') as requests, os.fdopen(stdin_w, 'wb') as writer, \
            os.fdopen(stdout_r, 'rb') as reader, os.fdopen(stdout_w, 'wb') as responses:
        server.process = SimpleNamespace(stdin=writer, stdout=reader, poll=lambda: None)
        monkeypatch.setattr(bridge, 'SERVER', server)
        ready = threading.Event()
        result = []
        def run_turn():
            with bridge.LOCK:
                ready.set()
                result.append(server.receive(lambda v: v.get('method') == 'turn/completed', timeout=4))
        turn = threading.Thread(target=run_turn)
        turn.start()
        assert ready.wait(1)
        verified = []
        probe = threading.Thread(target=lambda: verified.append(bridge.app_responding()))
        probe.start()
        assert select.select([requests], [], [], 1)[0]
        request = json.loads(requests.readline())
        assert request['method'] == 'thread/loaded/list'
        responses.write(b'{"method":"item/agentMessage/delta","params":{"delta":"hello"}}\n')
        responses.write(b'{"id":1,"result":{"data":[]}}\n')
        if respond:
            responses.write(b'{"id":2,"result":{"data":[]}}\n')
        responses.flush()
        probe.join(1.5)
        assert verified == [respond]
        assert turn.is_alive()
        responses.write(b'{"method":"turn/completed"}\n')
        responses.flush()
        turn.join(1)
        assert result == [{'method': 'turn/completed'}]
        assert server.messages == ['hello']


@pytest.mark.parametrize('second_valid', [True, False])
def test_overlapping_health_checks_each_require_a_fresh_rpc(monkeypatch, second_valid):
    import json
    import queue
    import select
    import threading
    from concurrent.futures import ThreadPoolExecutor

    server = bridge.AppServer.__new__(bridge.AppServer)
    server.seq = 0
    server.buffer = b''
    server.probes = queue.Queue(maxsize=1)
    stdin_r, stdin_w = os.pipe()
    stdout_r, stdout_w = os.pipe()
    with os.fdopen(stdin_r, 'rb', buffering=0) as requests, os.fdopen(stdin_w, 'wb') as writer, \
            os.fdopen(stdout_r, 'rb') as reader, os.fdopen(stdout_w, 'wb', buffering=0) as responses, \
            ThreadPoolExecutor(max_workers=2) as pool:
        server.process = SimpleNamespace(stdin=writer, stdout=reader, poll=lambda: None)
        monkeypatch.setattr(bridge, 'SERVER', server)
        first = pool.submit(bridge.app_responding)
        assert select.select([requests], [], [], 1)[0]
        assert json.loads(requests.readline())['id'] == 1
        entered = threading.Event()

        def overlap():
            entered.set()
            return bridge.app_responding()

        second = pool.submit(overlap)
        assert entered.wait(1)
        assert not select.select([requests], [], [], 0.05)[0]
        responses.write(b'{"id":1,"result":{"data":[]}}\n')
        assert first.result(timeout=1)
        assert select.select([requests], [], [], 1)[0]
        assert json.loads(requests.readline())['id'] == 2
        responses.write(b'{"id":1,"result":{"data":[]}}\n')
        reply = {'id': 2, 'result': {'data': [] if second_valid else [None]}}
        responses.write(json.dumps(reply).encode() + b'\n')
        assert second.result(timeout=1) is second_valid
        assert server.probes.empty()
