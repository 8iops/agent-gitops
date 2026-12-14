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


@pytest.mark.parametrize('name', ['town-test-courier', 'town-test-host', 'town-test-scout',
                                  'centurion-aurora'])
def test_guest_scope(name):
    cfg = config(name)
    directory = SimpleNamespace(st_uid=0, st_mode=stat.S_IFDIR | 0o755)
    installed = SimpleNamespace(st_uid=0, st_mode=stat.S_IFREG | 0o644)
    with patch.object(Path, 'lstat', side_effect=[directory] + [installed] * len(guest.FILES)):
        guest.validate(cfg)
    env = guest.environment(cfg)
    test = name.startswith('town-test-')
    assert env['RE8CH_MCP_ORGANIZATION'] == ('re8ch' if test else 'admin')
    env['AGENT_TOWN_RE8CH_MCP_URL'] = 'http://127.0.0.1:8766/mcp'
    if test:
        env['AGENT_TOWN_ISOLATED_GUEST'] = '1'
    with patch.dict(os.environ, env, clear=True), patch.object(os, 'geteuid', return_value=0), patch.object(bridge.subprocess, 'Popen') as launch, \
            patch.object(bridge.AppServer, 'request'), patch.object(bridge.AppServer, 'write'):
        bridge.AppServer()
        args = launch.call_args.args[0]
        assert 'mcp_servers.re8ch_tenant.required=true' in args
        assert ('mcp_servers.github.required=true' in args) == test
        assert ('mcp_servers.github.enabled_tools=["fetch_issue"]' in args) == test
        assert any('re8ch_admin' in a for a in args) == (not test)
        if test:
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
