import hashlib
import json
from unittest.mock import Mock, call

import pytest
from product.github_apps import multi_delivery as delivery
import owner_worker as worker
import owner_wake as w


PINS = {
    1482162258: 'e7f4cec2b61b213331b052f253c9cbdebdaca17a',
    1427102412: '58d7ad02ef6c91c57b5217601773a40c9635bc86',
    1386797500: '46420fe7e1be976c1cd63f549dd2324e03f27690',
    1461281689: 'd8573db9736e0b33327178aee169dfbbe65780f1',
}


@pytest.fixture(params=sorted(PINS))
def case(monkeypatch, tmp_path, request):
    rid = request.param
    monkeypatch.setattr(w, 'workflow_pin', lambda repository, target, get, default: PINS[target])
    monkeypatch.setenv('AGENT_TOWN_AGENT_REF', 'centurion-zenith')
    monkeypatch.setattr(w.time, 'time', lambda: 9000)
    root = '/repos/re8ch/example'
    url = 'https://github.com/re8ch/example/issues/46'
    base, head, oid, fence, digest = 'a'*40, 'b'*40, 'c'*40, 'd'*32, 'e'*64
    item = dict(id=42, number=46, html_url=url, title='task', body='', state='open',
                assignees=[], locked=False, labels=[dict(name='agent:working')])
    state = dict(url=url, issue=46, revision=base, consumed='f'*64, consumed_at=8800,
                 agent='zenith', multi=True, state='unconfirmed', approval='42', run='123',
                 fence=fence, task_sha256=hashlib.sha256(b'task\n\n').hexdigest(),
                 handoff=dict(head=head, digest=digest, attempt='1'))
    run = dict(id=123, status='completed', conclusion='success', run_attempt=1,
               repository=dict(id=rid), head_repository=dict(id=rid), head_sha=base,
               head_branch='main', path=w.FLOW, event='issue_comment')
    job = dict(name=f'8i-receipt-v1 46 {head} {digest} {fence}', conclusion='success',
               run_id=123, run_attempt=1)
    commit = dict(message=f'8i zenith repair for #46\n\nReviewed patch SHA256 {digest}',
                  verification=dict(verified=True))
    responses = {
        '/git/ref/heads/8i-claims/issue-46': dict(object=dict(sha=oid)),
        '/git/ref/heads/8i/repair-46': dict(object=dict(sha=head)),
        '/branches/main': dict(protected=True, commit=dict(sha=base)),
        '/contents/' + w.FLOW + '?ref=' + base: dict(sha=PINS[rid]),
        '/actions/runs/123/attempts/1/jobs?per_page=100': dict(total_count=1, jobs=[job]),
        '/commits/' + head: dict(sha=head, author=dict(id=41898282, login='github-actions[bot]'),
                                commit=commit, parents=[dict(sha=base)]),
        '/pulls?state=all&head=re8ch:8i/repair-46&per_page=1': [],
        '/issues/46': item,
    }
    latest = {}
    def get(method, path, data):
        assert method == 'GET' and data is None and path.startswith(root)
        path = path[len(root):]
        if path == '/git/commits/' + oid:
            return dict(message='8i owner queue v1\n' + json.dumps(state))
        if path == '/actions/runs/123':
            result = dict(run, **latest)
            latest.update(updated_at='new')
            return result
        return responses[path]
    api = Mock(root=root, scope=f're8ch/id-{rid}', side_effect=get)
    submit = Mock(return_value=dict(actor='zenith-of-8i[bot]', number=77))
    monkeypatch.setattr(w, 'submit', submit)
    def process():
        delivery.peer.process(api, item, 'zenith', Mock(), tmp_path)
    return locals()


def test_once(case):
    case['process']()
    case['process']()
    case['submit'].assert_called_once_with(case['api'].scope, 46)


def test_other_actor(case):
    case['submit'].return_value['actor'] = 'solaris-of-8i[bot]'
    with pytest.raises(worker.edits.Rejected):
        case['process']()


@pytest.mark.parametrize('field,patch', [
    ('state', dict(agent='solaris')), ('state', dict(receipt='x')), ('state', dict(state='complete')),
    ('state', dict(consumed_at=7200)), ('state', dict(consumed_at=9001)), ('state', dict(consumed='bad')),
    ('run', dict(head_branch='next')), ('run', dict(run_attempt=2)), ('run', dict(repository=dict(id=4))),
    ('run', dict(conclusion='failure')), ('run', dict(status='in_progress')), ('run', dict(path='other')),
    ('job', dict(name='other')), ('job', dict(conclusion='failure')), ('item', dict(title='edited')),
    ('commit', dict(verification=dict(verified=False))),
    ('/branches/main', dict(protected=False)), ('/git/ref/heads/8i/repair-46', dict(object=dict(sha='x'))),
])
def test_invalid(case, field, patch):
    (case['responses'] if field.startswith('/') else case)[field].update(patch)
    try:
        case['process']()
    except worker.edits.Rejected:
        pass
    case['submit'].assert_not_called()
    assert not list(case['tmp_path'].iterdir())


def test_timeout_no_repost(case):
    case['submit'].side_effect = TimeoutError
    with pytest.raises(TimeoutError):
        case['process']()
    case['process']()
    case['submit'].assert_called_once()


def test_reject_other_product_pin(case):
    pin = next(v for k, v in PINS.items() if k != case['rid'])
    case['responses']['/contents/' + w.FLOW + '?ref=' + case['base']]['sha'] = pin
    with pytest.raises(worker.edits.Rejected):
        case['process']()
    case['submit'].assert_not_called()


def test_unknown_scope_never_notifies(case):
    case['api'].scope = 're8ch/id-999'
    case['process']()
    case['submit'].assert_not_called()


@pytest.mark.parametrize('name', ['master', 'ops/bootstrap'])
def test_wake_uses_protected_default(case, name):
    from urllib.parse import quote
    case['api'].default_branch = name
    case['run']['head_branch'] = name
    case['responses']['/branches/' + quote(name, safe='')] = case['responses'].pop('/branches/main')
    case['process']()
    case['submit'].assert_called_once_with(case['api'].scope, 46)


def test_wake_rejects_old_default(case):
    case['api'].default_branch = 'master'
    with pytest.raises(worker.edits.Rejected):
        case['process']()
    case['submit'].assert_not_called()
