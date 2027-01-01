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


def test_the_model_never_sees_the_apps_themselves():
    config = tomllib.loads('\n'.join(tools.SETTINGS))
    assert config['apps'] == dict(_default=dict(enabled=False, destructive_enabled=False, open_world_enabled=False))
    assert [s['name'] for s in tools.specs()] == ['describe_app_tool', 'read_app']
    assert all(set(s['inputSchema']['properties']['tool']['enum']) == tools.READS for s in tools.specs())


def test_no_listed_read_changes_anything():
    verbs = {'send', 'create', 'update', 'delete', 'trash', 'archive', 'forward', 'reply', 'draft', 'share', 'write',
             'modify', 'apply', 'move', 'copy', 'upload', 'merge', 'respond', 'execute', 'exec', 'manage', 'label'}
    # A job's status, a draft's text, and a bookkeeping id that Figma asks for before reading.
    reads = {'canva.get-create-design-async-job', 'vidiq.vidiq_social_post_draft_get', 'figma.create_session'}
    for tool in tools.READS - reads:
        assert not verbs & set(tool.split('.')[1].replace('merge_request', '').replace('-', '_').split('_')), tool


def ask(call='c1', name='read_app', turn='turn', **args):
    return dict(id='r-' + call, method='item/tool/call',
                params=dict(threadId='th', turnId=turn, callId=call, tool=name, arguments=args))


def run(events, used):
    replies = iter([dict(account=dict(type='chatgpt')), dict(thread=dict(id='th'))])
    done = [dict(method='item/completed', params=dict(threadId='th', turnId='turn',
                 item=dict(type='agentMessage', text='{"reply":"ok"}'))),
            dict(method='turn/completed', params=dict(threadId='th', turn=dict(id='turn', status='completed')))]
    frames = iter([dict(id=4, result=dict(turn=dict(id='turn'))), *events, *done])
    channel = Mock()
    channel.request = lambda n, method, params: {} if n == 1 else next(replies)
    channel.receive = lambda: next(frames)
    assert edits._turn(channel, '/tmp/clean', 'x', schema={}, documentation=False, used=used)[0] == '{"reply":"ok"}'
    return [c.args[0] for c in channel.write.call_args_list]


def test_a_listed_read_is_forwarded_and_answered():
    used = []
    shown = dict(method='item/started', params=dict(threadId='th', turnId='turn',
                 item=dict(type='dynamicToolCall', tool='read_app')))
    sent = run([shown, ask(tool='gmail.search_emails', arguments='{"query":"x"}'),
                dict(id=101, result=dict(content=[dict(type='text', text='found')]))], used)
    assert sent[0] == dict(id=101, method='mcpServer/tool/call', params=dict(
        threadId='th', server='codex_apps', tool='gmail.search_emails', arguments=dict(query='x')))
    assert sent[1] == dict(id='r-c1', result=dict(success=True, contentItems=[dict(type='inputText', text='found')]))
    assert used == ['gmail.search_emails']


@pytest.mark.parametrize('args', [
    dict(tool='gmail.send_email', arguments='{}'), dict(tool='gmail.search_emails', arguments='[]'),
    dict(tool='gmail.search_emails', arguments='no'), dict(tool=['gmail.search_emails'], arguments='{}'), {}])
def test_anything_else_is_refused_and_never_forwarded(args):
    used = []
    reply, = run([ask(**args)], used)
    assert reply['id'] == 'r-c1' and reply['result']['success'] is False and used == []


def test_foreign_repeated_and_unopened_calls_stop_the_turn():
    good = dict(tool='gmail.search_emails', arguments='{}')
    for events, used in (([ask(turn='other', **good)], []), ([ask(name='exec', **good)], []),
                         ([ask(**good), ask(**good)], []), ([ask(**good)], None),
                         ([dict(method='item/started', params=dict(threadId='th', turnId='turn', item=dict(
                             type='mcpToolCall', server='codex_apps', tool='gmail.search_emails')))], [])):
        with pytest.raises(edits.Unconfirmed):
            run(events, used)


def test_describe_limit_and_failures():
    status = dict(data=[dict(name='codex_apps', tools={'notion.search': dict(description='d', inputSchema={}, x=1)})])
    session = tools.Session('th', 'turn', [])
    describe = dict(name='describe_app_tool', tool='notion.search')
    first, = session.call(ask('c1', **describe))
    assert first['method'] == 'mcpServerStatus/list'
    assert session.call(ask('c2', **describe)) == []  # shares the same listing
    shown = session.result(dict(id=first['id'], result=status))
    assert [a['id'] for a in shown] == ['r-c1', 'r-c2']
    assert json.loads(shown[0]['result']['contentItems'][0]['text']) == dict(description='d', inputSchema={})
    assert session.call(ask('c3', **describe))[0]['result'] == shown[0]['result']

    def read(call, **reply):
        sent, = session.call(ask(call, tool='notion.search', arguments='{}'))
        return session.result(dict(id=sent['id'], **reply))[0]['result']
    assert not read('c4', error=dict(message='x'))['success']
    assert not read('c5', result=dict(isError=True, content=[dict(type='text', text='x')]))['success']
    both = read('c6', result=dict(content=[dict(type='text', text='Action completed.')], structuredContent=dict(a=1)))
    assert both['contentItems'][0]['text'] == '{"a": 1}'
    assert len(read('c7', result=dict(content=[dict(type='text', text='x' * 70000)]))['contentItems'][0]['text']) < 60100
    for n in range(8, 41):
        session.call(ask(f'c{n}', tool='notion.search', arguments='{}'))
    assert session.call(ask('c41', tool='notion.search', arguments='{}'))[0]['result']['success'] is False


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
    ('read', 'owner', True), ('', 'owner', False), ('write', 'owner', True), ('yes', 'owner', False), ('write', 'guest', False), ('read', 'guest', False)])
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


def change(call, tool, name='change_app'):
    return ask(call, name=name, tool=tool, arguments='{}')


POST, PAGE = 'hubspot.manage_social_posts', 'notion.notion-create-pages'


def test_changes_need_the_write_level(monkeypatch):
    monkeypatch.setenv('CENTURION_OWNER_TOOLS', 'read')
    session = tools.Session('th', 'turn', tools.Used())
    with pytest.raises(ValueError):
        session.call(change('c1', PAGE))
    for name in ('read_app', 'describe_app_tool'):
        assert session.call(change(name, PAGE, name))[0]['result']['success'] is False
    monkeypatch.setenv('CENTURION_OWNER_TOOLS', 'write')
    assert [s['name'] for s in tools.specs()] == ['describe_app_tool', 'read_app', 'change_app']
    session = tools.Session('th', 'turn', tools.Used())
    assert session.call(change('c1', PAGE))[0]['params']['tool'] == PAGE
    assert session.call(change('c2', PAGE, 'read_app'))[0]['result']['success'] is False
    assert session.call(change('c3', 'gmail.search_emails'))[0]['result']['success'] is False


def test_changes_never_touch_mail_calendars_money_or_deletion():
    for tool in tools.CHANGES:
        app, name = tool.split('.')
        assert app in ('notion', 'hubspot', 'canva', 'figma', 'vidiq', 'ahrefs')
        assert app not in ('vidiq', 'ahrefs') or tool in tools.PUBLISHES
        assert not {'delete', 'email', 'calendar', 'ad', 'ads', 'checkout'} & set(name.replace('-', '_').split('_')), tool


def test_a_figma_diagram_can_get_the_board_it_needs():
    assert {'figma.whoami', 'figma.create_new_file', 'figma.generate_diagram'} <= tools.ALLOWED


def test_nothing_is_published_after_private_data_was_read(monkeypatch):
    monkeypatch.setenv('CENTURION_OWNER_TOOLS', 'write')
    session = tools.Session('th', 'turn', tools.Used())
    assert 'method' in session.call(change('c1', POST))[0]
    session.call(change('c2', 'gmail.search_emails', 'read_app'))
    assert session.call(change('c3', POST))[0]['result']['success'] is False
    assert 'method' in session.call(change('c4', PAGE))[0]


@pytest.mark.parametrize('read', ('supabase.query_logs', 'zoom.search_meetings'))
@pytest.mark.parametrize('post', ('vidiq.vidiq_social_post_publish', 'ahrefs.social-media-post-create'))
def test_new_private_apps_close_every_way_to_publish(monkeypatch, read, post):
    monkeypatch.setenv('CENTURION_OWNER_TOOLS', 'write')
    session = tools.Session('th', 'turn', tools.Used())
    assert 'method' in session.call(change('c1', read, 'read_app'))[0]
    assert session.call(change('c2', post))[0]['result']['success'] is False


@pytest.mark.parametrize('tool', ('figma.use_figma', 'supabase.execute_sql', 'canva.upload-asset-from-url',
                                  'vidiq.vidiq_generate_video', 'zoom.meeting_create', 'stripe.stripe_api_write'))
def test_risky_tools_of_the_new_apps_stay_closed(tool):
    assert tool not in tools.ALLOWED


def test_changes_are_limited_and_announced_once(monkeypatch):
    monkeypatch.setenv('CENTURION_OWNER_TOOLS', 'write')
    told = Mock()
    session = tools.Session('th', 'turn', tools.Used(told))
    for n in range(tools.CHANGED):
        assert 'method' in session.call(change(f'c{n}', PAGE))[0]
    assert session.call(change('last', PAGE))[0]['result']['success'] is False
    told.assert_called_once_with()


def test_an_interrupted_change_is_never_repeated(tmp_path, monkeypatch):
    monkeypatch.setenv('CENTURION_OWNER_TOOLS', 'write')
    turns = []

    def invoke(prompt, *, schema, documentation, used=None):
        turns.append(1)
        used.changing()
        raise edits.Unconfirmed('x')
    monkeypatch.setattr(peer.edits, '_invoke', invoke)
    with pytest.raises(edits.Unconfirmed):
        peer.respond(Z, OWNER, tmp_path, lambda: None, threading.Lock())
    result = peer.respond(Z, OWNER, tmp_path, lambda: None, threading.Lock())
    assert len(turns) == 1 and result['publicReply'] == peer.CHANGED_REPLY


@pytest.mark.parametrize('is_order', [False, True])
def test_owner_private_reply_does_not_tag_public_work(monkeypatch, is_order):
    import hashlib
    import io

    route, ref = OWNER['routeRef'], OWNER['messageRef']
    message = {k: v for k, v in OWNER.items() if k != 'owner'}
    if is_order:
        message['body'] = ('WORK ORDER v1\nrepository: fixture-org/fixture-repo\nrevision: ' + 'a' * 40 +
                           '\nissue: https://github.com/fixture-org/fixture-repo/issues/42\n\nSynthetic task')
    text = 'Synthetic reply https://github.com/fixture-org/fixture-repo/pull/123'
    answer = dict(event_id='inbox-' + hashlib.sha256((route + '/' + ref).encode()).hexdigest(),
                  status='completed', publicReply=text, tools=[] if is_order else ['gmail.search_emails'])
    monkeypatch.setenv('AGENT_TOWN_AGENT_REF', Z)
    monkeypatch.setenv('CENTURION_SOURCE_REVISION', 'a' * 40)
    monkeypatch.setenv('CENTURION_OWNER_WORK', 'chatgpt-account')
    monkeypatch.setenv('CENTURION_WORK_SENDER_SHA256', hashlib.sha256(b'owner').hexdigest())
    monkeypatch.setattr(proxy, 'sealed_session', lambda: ('fixture-token', '', 're8ch'))
    monkeypatch.setattr(proxy, 'require_re8ch', lambda *_: None)
    monkeypatch.setattr(proxy, 'WORKING', threading.Event())
    peer_call, work_call = Mock(return_value=answer), Mock(return_value=answer)
    monkeypatch.setattr(proxy, 'peer_request', peer_call)
    monkeypatch.setattr(proxy, 'owner_request', work_call)
    reports, events, acks = [], [], []

    def open_fixture(req, timeout):
        params = json.loads(req.data)
        name = req.full_url.rsplit('/', 1)[-1]
        if name == 'list':
            result = dict(messages=[message])
        elif name == 'report':
            reports.append(params)
            result = dict(accepted=True)
        elif name == 'ack':
            acks.append(params['messageRef'])
            result = dict(accepted=True)
        elif name == 'record':
            events.extend(params['events'])
            result = dict(accepted=1)
        else:
            raise AssertionError(name)
        return io.BytesIO(json.dumps(dict(operationId='fixture', result=result)).encode())

    transport = Mock(open=open_fixture)
    assert proxy.poll_inbox(transport) == 'delivered'
    assert (peer_call.call_count, work_call.call_count) == ((0, 1) if is_order else (1, 0))
    assert reports[-1]['reply'] == text and acks == [ref]
    assert len(events) == 1 and events[0]['kind'] == 'task_end'
    assert events[0]['workRef'] == ('workorder:' + ref if is_order else None)
