import json
from pathlib import Path
import sys
import threading
import tomllib
from unittest.mock import Mock, patch

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'runtime/agent-town'))
try:
    import owner_multi  # loaded here because peer_reply imports it later
    import coord_tools as tools
    import mcp_proxy as proxy
    import owner_edits as edits
    import peer_reply as peer
finally:
    sys.path.pop(0)

Z = 'centurion-zenith'
OWNER = dict(routeRef='direct:' + Z, messageRef='msg_' + 'a' * 32, threadRef='', sender='owner',
             replyTo=None, body='今天有什么会？', owner=True)


def test_every_app_is_closed_except_named_tools():
    apps = tomllib.loads('\n'.join(tools.settings()))['apps']
    assert apps.pop('_default') == dict(enabled=False, destructive_enabled=False, open_world_enabled=False)
    assert set(apps) == {c for c, _ in tools.APPS.values()}
    for app in apps.values():
        assert app['default_tools_enabled'] is False and app['destructive_enabled'] is False
        assert app['tools'] and all(t == dict(enabled=True) for t in app['tools'].values())


def test_no_listed_tool_changes_anything():
    verbs = {'send', 'create', 'update', 'delete', 'trash', 'archive', 'forward', 'reply', 'draft', 'share', 'write',
             'modify', 'apply', 'move', 'copy', 'upload', 'merge', 'respond', 'execute', 'exec', 'manage', 'label'}
    for tool in tools.ALLOWED:
        assert not verbs & set(tool.split('.')[1].replace('merge_request', '').replace('-', '_').split('_')), tool


def started(**item):
    return dict(method='item/started', params=dict(threadId='th', turnId='turn', item=dict(type='mcpToolCall', **item)))


def turn(events, used):
    replies = iter([dict(account=dict(type='chatgpt')), dict(thread=dict(id='th'))])
    done = [dict(method='item/completed', params=dict(threadId='th', turnId='turn',
                 item=dict(type='agentMessage', text='{"reply":"ok"}'))),
            dict(method='turn/completed', params=dict(threadId='th', turn=dict(id='turn', status='completed')))]
    frames = iter([dict(id=4, result=dict(turn=dict(id='turn'))), *events, *done])
    channel = Mock()
    channel.request = lambda n, method, params: {} if n == 1 else next(replies)
    channel.receive = lambda: next(frames)
    return edits._turn(channel, '/tmp/clean', 'x', schema={}, documentation=False, used=used)


def test_turn_collects_only_listed_tools():
    used = []
    read = started(server='codex_apps', tool='gmail.search_emails')
    assert turn([read, read], used)[0] == '{"reply":"ok"}'
    assert used == ['gmail.search_emails']
    for item in (dict(server='codex_apps', tool='gmail.send_email'), dict(server='other', tool='gmail.search_emails')):
        with pytest.raises(edits.Unconfirmed):
            turn([started(**item)], [])
    with pytest.raises(edits.Unconfirmed):
        turn([read], None)


def test_apps_reach_the_server_only_when_asked():
    import os
    import stat
    auth = Mock(st_uid=os.getuid(), st_nlink=1, st_mode=stat.S_IFREG | 0o600)
    for used in (None, []):
        with patch.object(Path, 'lstat', return_value=auth), patch.object(Path, 'is_symlink', return_value=False), \
                patch.object(os.path, 'lexists', return_value=False), \
                patch.object(edits, '_turn', return_value=('{}', 0)), patch.object(edits.subprocess, 'Popen') as launch:
            edits._invoke('x', documentation=False, used=used)
        args = launch.call_args.args[0]
        assert ('features.apps=true' in args) == (used is not None)
        if used is not None:
            assert args.index('features.apps=true') > args.index('features.apps=false')


@pytest.mark.parametrize('flag,who,opened', [
    ('read', 'owner', True), ('', 'owner', False), ('write', 'owner', False), ('read', 'guest', False)])
def test_only_the_owner_gets_the_apps(tmp_path, monkeypatch, flag, who, opened):
    monkeypatch.setenv('CENTURION_OWNER_TOOLS', flag)

    def invoke(prompt, *, schema, documentation, used=None):
        assert (used is not None) == opened
        if opened:
            used.append('google_calendar.search_events')
        return '{"reply":"ok"}', 5
    monkeypatch.setattr(peer.edits, '_invoke', invoke)
    message = OWNER if who == 'owner' else dict({k: v for k, v in OWNER.items() if k != 'owner'}, guest=True)
    result = peer.respond(Z, message, tmp_path, lambda: None, threading.Lock())
    assert result['tools'] == (['google_calendar.search_events'] if opened else [])


def test_a_colleague_never_gets_the_apps(tmp_path, monkeypatch):
    monkeypatch.setenv('CENTURION_OWNER_TOOLS', 'read')

    def invoke(prompt, *, schema, documentation):
        return '{"reply":"ok"}', 5
    monkeypatch.setattr(peer.edits, '_invoke', invoke)
    message = {k: v for k, v in OWNER.items() if k != 'owner'}
    message['sender'] = peer.PEERS['centurion-solaris']
    assert peer.respond(Z, message, tmp_path, lambda: None, threading.Lock())['tools'] == []


@pytest.mark.parametrize('owner,used,ok', [
    (True, ['gmail.read_email'], True), (True, ['gmail.send_email'], False), (False, ['gmail.read_email'], False),
    (False, [], True)])
def test_proxy_checks_the_reported_tools(monkeypatch, owner, used, ok):
    response = Mock(status=200, read=lambda n: json.dumps(dict(model_auth='chatgpt-account', tools=used)).encode())
    monkeypatch.setattr(proxy, 'OwnerSocket', lambda *a, **kw: Mock(getresponse=lambda: response))
    message = dict(OWNER, owner=owner)
    if ok:
        assert proxy.peer_request(message)['tools'] == used
    else:
        with pytest.raises(proxy.BoundaryError):
            proxy.peer_request(message)
