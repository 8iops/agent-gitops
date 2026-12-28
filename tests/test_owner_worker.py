from pathlib import Path
from unittest.mock import patch
from tempfile import TemporaryDirectory
import base64
import hashlib
import json
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'runtime/agent-town'))
try:
    import owner_worker as worker
finally:
    sys.path.pop(0)


class WorkerTest(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.order = dict(issue=1, agent='zenith', fence='f'*32, revision='a'*40,
                          path='runtime/agent-town/bridge.py', first=1, last=1,
                          description='correct count')
        self.issue = dict(number=1, state='open', labels=[dict(name=x) for x in worker.LABELS])
        self.bot = dict(login='github-actions[bot]', type='Bot')
        self.posts = []
        self.data = b'count = 1\n'
        self.mode = '100644'
        self.blob = hashlib.sha1(b'blob 10\0' + self.data).hexdigest()
        self.calls = 0

    def api(self, method, route, data):
        self.assertTrue(route.startswith(worker.ROOT + '/'))
        if method == 'POST':
            self.assertEqual(route, worker.ROOT + '/issues/1/comments')
            receipt = dict(user=dict(login='zenith-of-8i[bot]', type='Bot', id=368899384), body=data['body'])
            self.posts.append(receipt)
            return receipt
        if route.endswith('/issues/1'):
            return self.issue
        if '/comments?' in route:
            return [dict(id=2, user=self.bot, body=worker.ORDER + json.dumps(self.order)), *self.posts]
        if '/commits/' in route:
            return dict(sha='a'*40, tree=dict(sha='b'*40))
        if '/trees/' in route:
            sha = route.split('/')[-1]
            part, child = {'b':('runtime','c'*40),'c':('agent-town','d'*40),
                           'd':('bridge.py',self.blob)}[sha[0]]
            leaf = sha.startswith('d')
            entry = dict(path=part, sha=child, type='blob' if leaf else 'tree',
                         mode=self.mode if leaf else '040000', size=len(self.data))
            return dict(sha=sha, truncated=False, tree=[entry])
        self.assertTrue(route.endswith('/blobs/' + self.blob))
        return dict(sha=self.blob, encoding='base64', content=base64.b64encode(self.data).decode())

    def turn(self, grant, source, description):
        self.calls += 1
        self.assertEqual(grant.agent, 'centurion-zenith')
        edit = dict(worker.edits.prompt_fields(grant, source), new='count = 2\n')
        return dict(edit=edit, tokens=10)

    def process(self, turn=None):
        with patch.object(worker.edits, 'propose', side_effect=turn or self.turn):
            worker.process(self.api, 1, 'zenith', lambda: None, Path(self.tmp.name))

    def test_post_and_replay(self):
        self.process()
        for marker in Path(self.tmp.name).iterdir():
            marker.unlink()
        self.process()
        self.assertEqual((len(self.posts), self.calls), (1, 1))
        result = json.loads(self.posts[0]['body'][len(worker.RESULT):])
        self.assertEqual(result['agent'], 'zenith')
        self.assertEqual(result['edit']['order'], self.order['fence'])

    def test_ambiguous_no_retry(self):
        with self.assertRaises(TimeoutError):
            self.process(TimeoutError())
        self.process()
        self.assertEqual((self.posts, self.calls), ([], 0))

    def test_reassigned(self):
        def turn(*args):
            self.order['agent'] = 'solaris'
            return self.turn(*args)
        self.process(turn)
        self.assertEqual((self.posts, self.calls), ([], 1))

    def test_ignored(self):
        self.bot['type'] = 'User'
        self.process()
        self.bot['type'] = 'Bot'
        self.bot['login'] = 'other[bot]'
        self.process()
        self.bot['login'] = 'github-actions[bot]'
        self.issue['labels'].pop()
        self.process()
        self.assertEqual(self.calls, 0)

    def test_forged_blob(self):
        self.data = b'count = 0\n'
        with self.assertRaises(worker.edits.Rejected):
            self.process()

    def test_symlink(self):
        self.mode = '120000'
        with self.assertRaises(worker.edits.Rejected):
            self.process()

    def test_bad_fence(self):
        self.order['fence'] = '../x'
        with self.assertRaises(worker.edits.Rejected):
            self.process()

    def test_broker(self):
        with patch.object(worker.http.client, 'HTTPConnection') as conn:
            reply = conn.return_value.getresponse.return_value
            reply.status = 200
            reply.read.return_value = b'{"token":"fixture","actor":"zenith-of-8i[bot]"}'
            with patch.dict(worker.os.environ, AGENT_TOWN_AGENT_REF="centurion-zenith"):
                self.assertEqual(worker.connect().agent, 'zenith')
            conn.assert_called_once_with('127.0.0.1', 8768, timeout=90)
            self.assertEqual(json.loads(conn.return_value.request.call_args.args[2]),
                             dict(repository='8iops/agent-gitops', write=True))

    def test_broker_wrong_worker(self):
        with patch.object(worker.http.client, 'HTTPConnection') as conn:
            reply = conn.return_value.getresponse.return_value
            reply.status = 200
            reply.read.return_value = b'{"token":"fixture","actor":"zenith-of-8i[bot]"}'
            with patch.dict(worker.os.environ, AGENT_TOWN_AGENT_REF="centurion-solaris"):
                with self.assertRaises(worker.edits.Rejected):
                    worker.connect()
