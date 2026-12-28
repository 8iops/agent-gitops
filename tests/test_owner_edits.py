from pathlib import Path
from unittest.mock import patch, Mock
import os
import sys
import stat
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'runtime/agent-town'))
try:
    import owner_edits as owner
finally:
    sys.path.pop(0)
Grant, Rejected, prompt_fields, validate = owner.Grant, owner.Rejected, owner.prompt_fields, owner.validate
from dataclasses import replace
import hashlib
import json
import unittest

source = b'# private surrounding text\nvalue = 1\n# end\n'
grant = Grant('inbox-1', 'centurion-zenith', '8iops/agent-gitops',
              'a'*40, 'runtime/agent-town/bridge.py', hashlib.sha256(source).hexdigest(), 2, 2)


def answer(**kw):
    values = dict(prompt_fields(grant, source), new='value = 2\n')
    values.update(kw)
    return json.dumps(values).encode()


class TestEdits(unittest.TestCase):
    def test_only_approved_lines(self):
        self.assertNotIn('private', json.dumps(prompt_fields(grant, source)))
        self.assertEqual(validate(grant, source, answer()), source.replace(b'1', b'2'))
        self.assertIs(type(validate(grant, source, answer())), bytes)

    def test_binding(self):
        for key in prompt_fields(grant, source):
            with self.subTest(key=key), self.assertRaises(Rejected):
                validate(grant, source, answer(**{key:'other'}))
        for path in ['../file', '/tmp/a', '.github/workflows/a', '.env', 'runtime/agent-town/../bridge.py']:
            with self.subTest(path=path), self.assertRaises(Rejected):
                validate(replace(grant, path=path), source, answer())

    def test_invalid_grant(self):
        for kw in [dict(first=0),dict(last=500),dict(agent='other'),dict(first=True),dict(repo='other'),
                   dict(revision='HEAD'),dict(order='bad\nline')]:
            with self.assertRaises(Rejected):
                validate(replace(grant, **kw), source, answer())

    def test_stale_content(self):
        with self.assertRaises(Rejected):
            validate(grant, source+b'# next\n', answer())

    def test_noncanonical(self):
        for raw in [b'{}',b'null',b'\xff',b'['*1600+b']'*1600, b'x'*24001,
                    b'{"agent":"bad",'+answer()[1:], answer(command='test'),
                    answer(new=1),answer(new='\ud800\n')]:
            with self.assertRaises(Rejected):
                validate(grant, source, raw)

    def test_line_limits(self):
        for text in ['value = 1\n','','   \n','v\0\n','changed','a'*8192+'\n',
                     'v\r\n','x\ry\n','a\u202eb\n']:
            with self.assertRaises(Rejected):
                validate(grant, source, answer(new=text))

    def test_no_echo(self):
        for text in ['Bearer '+('x'*30), '-----BEGIN PRIVATE KEY-----', 'auth.json', 'ghp_'+'x'*40]:
            with self.assertRaises(Rejected) as err:
                validate(grant, source, answer(new=text+'\n'))
            self.assertNotIn(text,str(err.exception))
            blob = (text+'\n').encode()
            with self.assertRaises(Rejected):
                prompt_fields(replace(grant, first=1,last=1,digest=hashlib.sha256(blob).hexdigest()),blob)

    def test_roundtrip(self):
        blob='中文\r\n正文\r\n保留\r\n'.encode()
        g=replace(grant,digest=hashlib.sha256(blob).hexdigest())
        resp=dict(prompt_fields(g,blob),new='新内容\r\n')
        self.assertEqual(validate(g,blob,json.dumps(resp).encode()),blob.replace('正文'.encode(),'新内容'.encode()))

def message(kind='agentMessage', text='{"new":"value = 2\\n"}'):
    return {'method':'item/completed','params':dict(threadId='th',turnId='turn',item=dict(type=kind,text=text))}


def receipt():
    return {'method':'turn/completed','params':dict(threadId='th',turn=dict(id='turn',status='completed'))}


class FakeChannel:
    def __init__(self, events, mode='chatgpt'):
        self.events = iter(events)
        self.mode = mode
        self.calls = {}

    def send(self, n, method, params):
        self.calls[method] = params

    def request(self,n,method,params):
        self.send(n,method,params)
        return {'initialize':{},'account/read':dict(account=dict(type=self.mode)),
                'thread/start':dict(thread=dict(id='th'))}[method]

    def receive(self):
        return next(self.events)


@patch.dict(os.environ, {'CODEX_HOME':'/owner','AGENT_TOWN_AGENT_REF':grant.agent,
                         'CENTURION_MODEL_SOURCE':'chatgpt-account'}, clear=True)
class TestOwner(unittest.TestCase):
    def setUp(self):
        self.started = dict(id=4,result=dict(turn=dict(id='turn')))
        self.usage = {'method':'thread/tokenUsage/updated','params':dict(
            threadId='th',turnId='turn',tokenUsage=dict(total=dict(totalTokens=42)))}

    def test_success(self):
        ch = FakeChannel([self.started, self.usage, message(),receipt()])
        with patch.object(owner,'_invoke',side_effect=lambda x:owner._turn(ch,'/tmp/clean',x)):
            result = owner.propose(grant,source,'increment value')
        self.assertEqual(result['tokens'],42)
        body = validate(grant,source,json.dumps(result['edit']).encode())
        self.assertEqual(hashlib.sha256(body).hexdigest(),result['sha256'])
        self.assertEqual(ch.calls['thread/start']['sandbox'],'read-only')
        self.assertTrue(ch.calls['thread/start']['ephemeral'])
        self.assertEqual(ch.calls['turn/start']['sandboxPolicy'],dict(type='readOnly',networkAccess=False))
        self.assertFalse(ch.calls['turn/start']['outputSchema']['additionalProperties'])
        self.assertEqual(json.loads(ch.calls['turn/start']['input'][0]['text']),
                         dict(task='increment value',original='value = 1\n'))
        self.assertEqual(ch.calls['turn/start']['outputSchema']['required'], ['new'])

    def test_native_structured_turn(self):
        schema = dict(type='object', properties=dict(approved=dict(type='boolean')),
                      required=['approved'], additionalProperties=False)
        raw = '{"approved":false}'
        ch = FakeChannel([self.started, self.usage, message(text=raw), receipt()])
        self.assertEqual(owner._turn(ch, '/tmp/clean', 'review', schema=schema), (raw, 42))
        self.assertEqual(ch.calls['turn/start']['outputSchema'], schema)
        self.assertNotIn('replacement lines', ch.calls['thread/start']['developerInstructions'])
        self.assertEqual(ch.calls['turn/start']['sandboxPolicy'], dict(type='readOnly',networkAccess=False))

    def test_missing_or_untrusted_receipt(self):
        wrong_thread = message()
        wrong_thread['params']['threadId']='another'
        wrong_turn = message()
        wrong_turn['params']['turnId']='wrong'
        error = receipt()
        error['params']['turn']['error']={'message':'private'}
        for events in [[message(),message(),receipt()],[wrong_thread],[wrong_turn],
                       [receipt()],[message()],[message(),error],[message('fileChange')],
                       [message('commandExecution')],[message('mcpToolCall')]]:
            with self.assertRaises(owner.Unconfirmed) as err:
                owner._turn(FakeChannel([self.started]+events),'/tmp/clean','test')
            self.assertNotIn('private',str(err.exception))

    def test_cannot_redirect(self):
        with patch.object(owner,'_invoke') as invoke:
            for raw in ['{"new":"update\\n","path":"other"}','not json',
                        '{"new":"first\\n","new":"next\\n"}','{"new":"value = 1\\n"}']:
                invoke.return_value = (raw,10)
                with self.assertRaises(Rejected):
                    owner.propose(grant,source,'increment')
            self.assertEqual(invoke.call_count,4)

    def test_preflight(self):
        with patch.object(owner,'_invoke') as invoke:
            for g,src,task in [(replace(grant,agent='centurion-solaris'),source,'x'),
                               (grant,source+b'changed','x'),(grant,source,'auth.json'),
                               (grant,source,'x'*2049)]:
                with self.assertRaises(Rejected):
                    owner.propose(g,src,task)
            os.environ['CODEX_HOME']='/tmp'
            with self.assertRaises(Rejected):
                owner.propose(grant,source,'x')
            invoke.assert_not_called()
        ch=FakeChannel([],mode='apiKey')
        with self.assertRaises(Rejected):
            owner._turn(ch,'/tmp/clean','x')
        self.assertNotIn('turn/start',ch.calls)

    def test_private_file_required(self):
        for mode in [stat.S_IFREG|0o640,stat.S_IFLNK|0o600]:
            with patch.object(Path,'lstat',return_value=Mock(st_uid=os.getuid(),st_nlink=1,st_mode=mode)), \
                    patch.object(owner.subprocess,'Popen') as launch:
                with self.assertRaises(Rejected):
                    owner._invoke('x')
                launch.assert_not_called()

    def test_server_limits(self):
        os.environ['OPENAI_API_KEY']='must-not-inherit'
        auth=Mock(st_uid=os.getuid(),st_nlink=1,st_mode=stat.S_IFREG|0o600)
        with patch.object(Path,'lstat',return_value=auth), patch.object(Path,'is_symlink',return_value=False), \
                patch.object(os.path,'lexists',return_value=False), patch.object(owner,'_turn',return_value=('{}',0)), \
                patch.object(owner.subprocess,'Popen') as launch:
            owner._invoke('x')
        args,kwargs=launch.call_args
        self.assertFalse(kwargs['shell'])
        self.assertNotIn('OPENAI_API_KEY',kwargs['env'])
        self.assertEqual(args[0][0],'/opt/codex/bin/codex-app-server')
        self.assertTrue({'features.shell_tool=false','features.unified_exec=false','mcp_servers={}',
                         'features.apps=false','features.plugins=false','features.hooks=false',
                         'web_search="disabled"','forced_login_method="chatgpt"'}.issubset(args[0]))

    def test_approval_request_refused(self):
        r,w=os.pipe()
        try:
            os.write(w,b'{"id":1,"method":"execCommandApproval"}\n')
            with os.fdopen(r,'rb') as reader:
                with self.assertRaises(Rejected):
                    owner._Channel(Mock(stdout=reader)).receive()
        finally:
            os.close(w)


def test_native_documentation_request():
    started = dict(id=4, result=dict(turn=dict(id='turn')))
    request = dict(id='r', method='item/tool/call', params=dict(threadId='th', turnId='turn',
                   callId='doc', tool='repair_public_docs', arguments=dict(page='go-json', find='Marshal')))
    notification = message('dynamicToolCall')
    notification['params']['item']['tool'] = 'repair_public_docs'
    channel = FakeChannel([started, request, notification, message(), receipt()])
    channel.write = Mock()
    with patch.object(owner.repair_web, 'fetch', return_value='Marshal API'):
        owner._turn(channel, '/tmp/clean', 'repair')
    assert channel.calls['thread/start']['dynamicTools'] == [owner.repair_web.SPEC]
    reply, = channel.write.call_args.args
    assert reply['id'] == 'r' and reply['result']['success']


def test_peer_reply_cannot_use_repair_tools():
    started = dict(id=4, result=dict(turn=dict(id='turn')))
    request = dict(id='r', method='item/tool/call', params=dict(threadId='th', turnId='turn',
                   callId='doc', tool='repair_public_docs', arguments=dict(page='go-json', find='Marshal')))
    channel = FakeChannel([started, request, message(), receipt()])
    with patch.object(owner.repair_web, 'fetch') as fetch:
        with unittest.TestCase().assertRaises(owner.Unconfirmed):
            owner._turn(channel, '/tmp/clean', 'reply', schema={}, documentation=False)
        fetch.assert_not_called()
    assert channel.calls['thread/start']['dynamicTools'] == []
