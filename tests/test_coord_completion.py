from pathlib import Path
import sys
from threading import Lock
from unittest.mock import Mock
import json

import pytest


@pytest.fixture
def repo(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / 'runtime/agent-town'))
    import coord_completion as c
    issue = dict(number=17, node_id='issue-id', html_url='https://github.com/example/product/issues/17',
                 title='Repair retries', body='Same event should return original', locked=False, state='open',
                 user=dict(type='User'), labels=[], assignees=[], comments=0, updated_at='2026-10-01T06:00:00Z')
    c.edits.register('example/id-42', 'example/product')
    class Repo:
        root = '/repos/example/product'
        scope = 'example/id-42'
        agent = c.actor(scope, 17)
        item = issue
        pr = dict(number=19, url='https://github.com/example/product/pull/19', mergedAt='2026-10-02T06:00:00Z',
                  mergeCommit=dict(oid='a'*40), baseRefName='main', baseRepository=dict(nameWithOwner='example/product', defaultBranchRef=dict(name='main')),
                  title='Fix retries', body='Closes #17')
        timeline = [dict(event='cross-referenced', created_at='2026-10-02T03:00:00Z')]
        run = dict(head_sha='b'*40, head_branch='main', event='push', status='completed', conclusion='success',
                   id=33, run_attempt=1)
        steps = [dict(name='Run python -m pytest -q', conclusion='success')]
        patch = [dict(filename='app/store.py', patch='+ if same: return prev'),
                 dict(filename='tests/test_retry.py', patch='+ assert retry() == prev')]
        changed = []
        writes = []
        decision = dict(action='close', reason='回归覆盖重试，主分支通过。', automated=True, tokens=22)
        infer = Mock(return_value=decision)
        def __call__(self, method, route, body):
            if route == '/graphql':
                return dict(data=dict(node=dict(id=self.item['node_id'], url=self.item['html_url'], lastEditedAt=None,
                            closedByPullRequestsReferences=dict(totalCount=1, nodes=[self.pr]))))
            assert route.startswith(self.root)
            path = route[len(self.root):].split('?')[0]
            if method == 'PATCH':
                assert path == '/issues/17'
                self.writes.append(body)
                return dict(self.item, **body)
            assert method == 'GET'
            if path == '/actions/runs':
                assert 'branch=' + self.run['head_branch'].replace('/', '%2F') + '&' in route
            return {
                '/issues/17/timeline': self.timeline, '/issues/17': self.item,
                '/git/ref/heads/' + self.run['head_branch'].replace('/', '%2F'): dict(object=dict(sha='b'*40)),
                '/pulls/19/files': self.patch, '/pulls/19': dict(changed_files=len(self.patch)),
                '/compare/'+'a'*40+'...'+'b'*40: dict(status='ahead', behind_by=0, files=self.changed),
                '/actions/runs': dict(total_count=1, workflow_runs=[self.run]),
                '/actions/runs/33/jobs': dict(total_count=1, jobs=[dict(id=11, head_sha='b'*40,
                                              run_id=33, conclusion='success', steps=self.steps)]),
            }[path]
        def go(self, agent=None):
            c.follow(self, agent or self.agent, Lock(), lambda: None, tmp_path, self.item.copy())
    db = Repo()
    monkeypatch.setattr(c.model, '_request', db.infer)
    return db


def test_single_actor_revalidates_and_closes_once(repo, tmp_path):
    from product.github_apps.owner_identity import WORKERS
    for who in WORKERS:
        repo.go(who)
    repo.go()
    assert repo.infer.call_count == 1
    assert repo.writes == [dict(state='closed', state_reason='completed')]
    receipt = json.loads(next(tmp_path.glob('.completion-*')).read_bytes())
    assert receipt['stage'] == 'closed' and receipt['reason'] == repo.decision['reason']


@pytest.mark.parametrize('action,automated', [('close', False), ('no_op', True)])
def test_no_op_survives_next_round(repo, action, automated):
    repo.decision.update(action=action, automated=automated)
    repo.go()
    repo.go()
    assert repo.infer.call_count == 1 and not repo.writes


@pytest.mark.parametrize('case', ['manual','physical','reopened','later','unmerged','fork','changed',
                                  'pending','no_tests','different_head','other_ref','assigned','blocked'])
def test_no_model_or_write_without_evidence(repo, case):
    if case == 'manual':
        repo.item['body'] = '需要人工验收'
    if case == 'physical':
        repo.item['body'] = 'Check this on a physical device'
    if case == 'reopened':
        repo.timeline[0]['event'] = 'reopened'
    if case == 'later':
        repo.item.update(updated_at='2026-10-03T06:00:00Z')
    if case == 'unmerged':
        repo.pr.update(mergedAt=None)
    if case == 'fork':
        repo.pr['baseRepository']['nameWithOwner'] = 'other/product'
    if case == 'changed':
        repo.changed.append(dict(filename='app/store.py'))
    if case == 'pending':
        repo.run['conclusion'] = None
    if case == 'no_tests':
        repo.steps[0]['name'] = 'checkout'
    if case == 'different_head':
        repo.run['head_sha'] = 'c'*40
    if case == 'other_ref':
        repo.pr['baseRefName'] = 'release'
    if case == 'assigned':
        repo.item['assignees'] = [dict(login='owner')]
    if case == 'blocked':
        repo.item['labels'] = [dict(name='do not automate')]
    repo.go()
    assert not repo.infer.call_count and not repo.writes


def test_human_intervention_during_inference(repo):
    def decide(*a):
        repo.item.update(locked=True)
        return repo.decision
    repo.infer.side_effect = decide
    repo.go()
    assert repo.infer.call_count == 1 and not repo.writes


@pytest.mark.parametrize('branch', ['master', 'ops/bootstrap'])
def test_completion_tracks_current_repository_default(repo, branch):
    repo.pr['baseRepository']['defaultBranchRef']['name'] = branch
    repo.run['head_branch'] = branch
    repo.go()
    assert not repo.writes
    repo.pr['baseRefName'] = branch
    repo.go()
    assert repo.writes == [dict(state='closed', state_reason='completed')]
