import datetime as dt
import unittest
from unittest.mock import patch

import delivery as d


class Delivery(unittest.TestCase):
    def setUp(self):
        self.now = dt.datetime.now(dt.timezone.utc)
        self.body = ' '.join(f'@{role}-of-8i[bot]' for role in d.ROLES)
        self.policy = dict(issuedAt=self.now.isoformat(),
                           expiresAt=(self.now + dt.timedelta(minutes=4)).isoformat(),
                           providerSandboxId='a' * 32, authorizationId=str(d.uuid.uuid4()),
                           commentId=17, bodySHA256=d.sha(self.body))
        self.item = dict(id=17, html_url=d.ISSUE + '#issuecomment-17',
                         issue_url='https://api.github.com/repos/' + d.REPO + '/issues/999', body=self.body)

    def bind(self, role):
        b = dict(agentRef='town-test-' + role, appId=d.ROLES[role], installationId=19,
                 runtimeUID=str(d.uuid.uuid4()), userId=str(d.uuid.uuid4()))
        self.policy['binding'] = b
        return dict(binding=dict(b), resource=self.item)

    def test_independent_and_replayable(self):
        refs = set()
        for role in d.ROLES:
            source = self.bind(role)
            job = d.task(self.policy, source, self.now)
            self.assertEqual(job['p_channel_ref'], 'town-test-' + role)
            self.assertIsNone(job['p_source_number'])
            self.assertEqual(job['p_source_kind'], 'manual')
            self.assertNotIn(self.body, str(job))
            refs.add(job['p_task_ref'])
            with patch.object(d, 'rpc', side_effect=AssertionError):
                self.assertEqual(d.deliver(self.policy, source, False, self.now)['task'], job['p_task_ref'])
        self.assertEqual(len(refs), 3)

    def test_refuse_foreign_or_changed(self):
        source = self.bind('host')
        for key in ('appId', 'installationId', 'userId', 'agentRef', 'runtimeUID'):
            bad = dict(source, binding=dict(source['binding'], **{key: 'foreign'}))
            with self.assertRaises(ValueError):
                d.task(self.policy, bad, self.now)
        for change in (dict(id=15), dict(html_url=d.ISSUE), dict(body='edited'), dict(issue_url='foreign')):
            with self.assertRaises(ValueError):
                d.task(self.policy, dict(source, resource=dict(self.item, **change)), self.now)
        with self.assertRaises(ValueError):
            d.task(self.policy, source, self.now + dt.timedelta(minutes=5))
        self.item['body'] = '@host-of-8i[bot]wrong'
        self.policy['bodySHA256'] = d.sha(self.item['body'])
        with self.assertRaises(ValueError):
            d.task(self.policy, source, self.now)

    def test_live_permit_and_receipt(self):
        source = self.bind('scout')
        b = source['binding']
        until = self.policy['expiresAt']
        permit = dict(purpose='tenant-agent', organizationRef='re8ch',
                      authorizationId=self.policy['authorizationId'], userId=b['userId'],
                      runtimeUID=b['runtimeUID'], providerSandboxId=self.policy['providerSandboxId'],
                      expiresAt=until, standingGrantUntil=until)
        with patch.object(d,'approval',return_value=self.policy):
            for rejected in [None] + [dict(permit, **{k: self.now.isoformat()}) for k in permit]:
                with patch.object(d,'rpc',side_effect=[[],rejected]) as rpc:
                    with self.assertRaises(ValueError):
                        d.deliver(self.policy,source,True,self.now)
                    self.assertEqual(rpc.call_count,2)
            job=d.task(self.policy,source,self.now)
            receipt=dict(taskRef=job['p_task_ref'],state='open',sourceUpdatedAt=self.policy['issuedAt'])
            with patch.object(d,'rpc',side_effect=[[],permit,receipt]) as rpc:
                self.assertTrue(d.deliver(self.policy,source,True,self.now)['published'])
                rpc.assert_called_with('publish_agent_channel_task',job)
