import importlib.util
import os
from pathlib import Path
import sys

import pytest

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'runtime/agent-town'))
SPEC=importlib.util.spec_from_file_location('isolated_runtime',ROOT/'runtime/agent-town/isolated_runtime.py')
module=importlib.util.module_from_spec(SPEC);SPEC.loader.exec_module(module)


def test_empty_guest_route_table_and_header_only_are_both_route_free():
    assert module.no_ipv4_routes('')
    assert module.no_ipv4_routes('Iface\tDestination\tGateway\tFlags\n')
    assert not module.no_ipv4_routes('Iface\tDestination\tGateway\tFlags\nlo\t00000000\t00000000\t0001\n')
    assert not module.no_ipv4_routes('eth0\t00000000\t0100000A\t0003\n')


def test_only_fixed_relay_ports_and_private_root_sockets_are_exposed():
    assert set(module.PORTS)=={8766,8767}
    assert set(module.PORTS.values())=={'/root/.re8ch/relay/mcp.sock','/root/.re8ch/relay/model.sock'}
    for path in ('/root/.re8ch/session.json','/tmp/other.sock','/root/.re8ch/relay/event.sock'):
        with pytest.raises(ValueError):module.forward_handler(path)


def test_model_environment_contains_only_placeholder_and_fixed_local_endpoints(monkeypatch):
    monkeypatch.setenv('AGENT_TOWN_COLLEAGUE_EXPIRES_AT','2026-12-07T15:50:00Z')
    for key in ('OPENAI_API_KEY','IDENTITY_SERVICE_KEY','GITHUB_TOKEN','RE8CH_MODEL_CREDENTIAL_FILE','RE8CH_AGENT_SESSION_FILE','HTTP_PROXY'):
        monkeypatch.setenv(key,'must-not-inherit')
    value=module.child_environment(9)
    assert value['OPENAI_API_KEY']=='local-relay-placeholder'
    assert value['OPENAI_BASE_URL']=='http://127.0.0.1:8767/v1'
    assert value['AGENT_TOWN_RE8CH_MCP_URL']=='http://127.0.0.1:8766/mcp'
    assert 'must-not-inherit' not in value.values()
    assert value['AGENT_TOWN_EVENT_SOCKET_FD']=='9'


def test_namespace_launcher_is_guest_only_loopback_and_drops_all_model_caps():
    source=(ROOT/'runtime/agent-town/isolated_runtime.py').read_text()
    assert "'/usr/bin/unshare','--net'" in source
    assert "--bounding-set=-all" in source and "--no-new-privs" in source
    model_source=(ROOT/'runtime/agent-town/bridge.py').read_text()
    assert "--reuid=10001" in model_source and "--clear-groups" in model_source
    assert "'--inh-caps=-all','--ambient-caps=-all'" in model_source
    assert "'/usr/bin/python3','-s'" in source
    assert "env['HOME'] = '/root'" in source
    assert "{'lo', 'sit0'}" in source and "'/proc/net/route'" in source
    assert "os.readlink('/proc/self/ns/net') == os.environ['AGENT_TOWN_PARENT_NETNS']" in source
    assert '49983' not in source and 'service_role' not in source


def test_model_cannot_write_driver_state_or_inherit_event_listener_by_default():
    source=(ROOT/'runtime/agent-town/bridge.py').read_text()
    assert "os.environ.get('AGENT_TOWN_DRIVER_HOME', os.environ['CODEX_HOME'])" in source
    assert 'subprocess.Popen(model_command(command)' in source
    assert "model_command(['git', '-C'" in source
    assert "['diff', '--binary', value['source_revision'], '--']" in source
    assert 'trusted provider exact source projection unavailable' in source
    assert 'pass_fds' not in source


def test_private_unix_listener_requires_root_peer_even_before_http(monkeypatch):
    import private_relay, struct
    monkeypatch.setattr(private_relay.socket, 'SO_PEERCRED', 17, raising=False)
    class Peer:
        def __init__(self, uid): self.uid=uid
        def getsockopt(self,*args): return struct.pack('3i',123,self.uid,0)
    server=object.__new__(private_relay.PrivateUnixHTTPServer)
    assert server.verify_request(Peer(0),None)
    assert not server.verify_request(Peer(10001),None)
