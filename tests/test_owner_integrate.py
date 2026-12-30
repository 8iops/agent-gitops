from unittest.mock import Mock
import pytest
from product.github_apps import owner_integrate as m


MOBILE = 're8ch/mobile-device-remote-operations'
PRODUCTS = {
    MOBILE: (1482162258, {'test', 'image'}),
    're8ch/user-hub': (1386797500, {'build', 'dependency-review', 'security-compliance',
                                   'Analyze (actions)', 'Analyze (javascript-typescript)', 'Analyze (python)', 'CodeQL'}),
    're8ch/comfy-cloud': (1427102412, {'test'}),
    're8ch/Emprico': (1461281689, {'validate', 'entry / context', 'Analyze (python)', 'Analyze (actions)', 'CodeQL'}),
}
def checks(repo):
    rows = [dict(name=n, head_sha='abc', status='completed', conclusion='success',
                 app=dict(id=57789 if n == 'CodeQL' else 15368)) for n in PRODUCTS[repo][1]]
    return dict(check_runs=rows, total_count=len(rows))


@pytest.mark.parametrize('repo', PRODUCTS)
def test_checks(repo):
    data = checks(repo)
    assert m.green(PRODUCTS[repo][1], data, 'abc')
    assert not m.green(PRODUCTS[repo][1], data, 'xyz')
    assert not m.green(PRODUCTS[repo][1], dict(data, total_count=1000), 'abc')
    for change in [dict(app={'id': 99}), dict(status='queued'), dict(conclusion='cancelled'),
                   dict(conclusion='failure'), dict(conclusion='skipped')]:
        bad = checks(repo)
        bad['check_runs'][0].update(change)
        assert not m.green(PRODUCTS[repo][1], bad, 'abc')


def test_skip_only_non_pr_publication():
    repo = 're8ch/user-hub'
    data = checks(repo)
    row = dict(data['check_runs'][0], name='publish', conclusion='skipped')
    data['check_runs'].append(row)
    data['total_count'] += 1
    assert m.green(PRODUCTS[repo][1], data, 'abc')
    row['name'] = 'security-compliance'
    assert not m.green(PRODUCTS[repo][1], data, 'abc')


def test_user_hold():
    item = dict(state='open', title='Fix sorting', body='', locked=False, user={'id':61690719},
                assignees=[], labels=[], milestone=None, reactions={'-1':0,'confused':0},
                sub_issues_summary={'total':0})
    assert m.leaf(item)
    for change in [dict(body='Keep open'),dict(body='phase 2'),dict(body='[ ] remaining'),
                   dict(state='closed'),dict(user={'id':1}),dict(labels=[dict(name='agent:blocked')]),
                   dict(sub_issues_summary={'total':1}), dict(assignees=['user'])]:
        assert not m.leaf(dict(item,**change))


@pytest.fixture
def case(monkeypatch):
    repo = 're8ch/comfy-cloud'
    monkeypatch.setattr(m.q, 'REPO', repo)
    monkeypatch.setattr(m.q, 'ROOT', '/repos/' + repo)
    monkeypatch.setenv('GITHUB_SHA', 'base')
    state = dict(state='complete',multi=True,revision='base',receipt='proof',agent='zenith',
                 handoff=dict(head='abc',digest='proof'),oid='claim')
    user = dict(type='Bot',login='zenith-of-8i[bot]',id=368899384)
    monkeypatch.setenv('GITHUB_REPOSITORY_ID', str(PRODUCTS[repo][0]))
    monkeypatch.setattr(m, 'required_checks', lambda api: PRODUCTS[repo][1])
    data = dict(id=PRODUCTS[repo][0])
    pr = dict(number=7,state='open',user=user,commits=1,body='original',title='verified',
              base=dict(repo=data,ref='main',sha='base'),head=dict(repo=data,ref='8i/repair-5',sha='abc'),
              mergeable=True,mergeable_state='clean',draft=True,node_id='PR')
    for name in 'comments review_comments assignees labels milestone requested_reviewers requested_teams locked auto_merge'.split():
        pr[name] = None
    monkeypatch.setattr(m.q,'status',lambda *_: state)
    monkeypatch.setattr(m.q,'pages',lambda *_: [])
    monkeypatch.setattr(m.q,'head',lambda *_: 'claim')
    monkeypatch.setattr(m,'receipt',lambda *_: dict(pr,body='original'))
    monkeypatch.setattr(m,'reviewed',lambda *_: True)
    monkeypatch.setattr(m.time,'sleep',lambda _: None)
    writes = []
    response = dict(data=dict(node=dict(merged=True, headRefOid='abc', mergeCommit=dict(oid='d'*40))))
    def api(method,path,body):
        if method == 'POST' and body['query'].startswith('query('):
            assert path == '/graphql' and body['variables'] == {'id': 'PR'}
            assert 'mergeCommit{oid}' in body['query']
            assert writes[-1] == 'PUT'
            return response
        if method!='GET':
            writes.append(method)
        if method=='POST':
            pr['draft']=False
            return dict(data=dict(markPullRequestReadyForReview=dict(pullRequest=dict(
                id='PR',isDraft=False,headRefOid='abc',baseRefOid='base'))))
        if method=='PUT':
            assert body==dict(sha='abc',merge_method='squash')
            return dict(merged=True,sha='d'*40)
        if '/check-runs' in path:
            return checks(repo)
        if '/git/ref/' in path:
            return dict(object=dict(sha='base'))
        return pr
    return locals()


def test_gate(case):
    assert m.integrate(case['api'],case['pr']) == 'merged'
    assert case['writes']==['POST','PUT']


@pytest.mark.parametrize('change',[dict(labels=['hold']),dict(comments=1),dict(commits=2),
                          dict(body='modified'),dict(state='closed'),dict(user={})])
def test_touched(case,change):
    case['pr'].update(change)
    m.integrate(case['api'],case['pr'])
    assert not case['writes']


def test_recheck(case,monkeypatch):
    monkeypatch.setattr(m,'reviewed',Mock(side_effect=[True,False]))
    m.integrate(case['api'],case['pr'])
    assert case['writes']==['POST']


def test_pending(case):
    case['state']['state']='unconfirmed'
    m.integrate(case['api'],case['pr'])
    assert not case['writes']


def test_mobile_ci_requires_image_and_test():
    snapshot = checks(MOBILE)
    assert {r['name'] for r in snapshot['check_runs']} == {'test', 'image'}
    for row in snapshot['check_runs']:
        assert not m.green(PRODUCTS[MOBILE][1], dict(total_count=1, check_runs=[row]), 'abc')
    skipped = dict(snapshot['check_runs'][0], name='publish-image', conclusion='skipped')
    snapshot['check_runs'].append(skipped)
    snapshot['total_count'] += 1
    assert m.green(PRODUCTS[MOBILE][1], snapshot, 'abc')
    skipped['name'] = 'test'
    assert not m.green(PRODUCTS[MOBILE][1], snapshot, 'abc')


def test_hardware_acceptance_stays_open(monkeypatch):
    monkeypatch.setattr(m.q, 'REPO', MOBILE)
    issue = dict(state='open', title='Fix empty hierarchy', body='', locked=False, user={'id':61690719},
                 sub_issues_summary={'total':0},
                 assignees=[], labels=[], milestone=None, reactions={'-1':0,'confused':0})
    assert m.leaf(issue)
    for text in ['Verify on POCO F4', 'Run on-device', 'manual verification', 'check real devices', '需要真机验收']:
        assert not m.leaf(dict(issue, body=text))


@pytest.mark.parametrize('patch', [dict(merged=False), dict(headRefOid='other'),
                                  dict(mergeCommit=None), dict(mergeCommit=dict(oid='f'*40))])
def test_merge_readback_requires_exact_signed_head_and_result(case, patch):
    case['response']['data']['node'].update(patch)
    with pytest.raises(ValueError):
        m.integrate(case['api'], case['pr'])
    assert case['writes'] == ['POST', 'PUT']


def test_partial_graphql_response_is_not_a_merge_receipt(case):
    case['response']['errors'] = [{}]
    with pytest.raises(ValueError):
        m.integrate(case['api'], case['pr'])
    assert case['writes'] == ['POST', 'PUT']


def test_project_browser_evidence(monkeypatch):
    for name, value in [('CHECK','build'), ('STEP','Chrome'), ('WORKFLOW','ci.yml')]:
        monkeypatch.setenv('OWNER_REQUIRED_' + name, value)
    pr = dict(head=dict(sha='abc'), body='repair\n\nCloses #1')
    run = dict(path='ci.yml', id=42, run_attempt=1, head_sha='abc',
               head_repository=dict(full_name=m.q.REPO), status='completed', conclusion='success')
    browser = dict(name='Chrome', conclusion='success')
    job = dict(name='build', head_sha='abc', steps=[browser], conclusion='success')
    def api(_, route, data):
        if '/jobs?' in route:
            return dict(total_count=1, jobs=[job])
        return dict(total_count=1, workflow_runs=[run])
    assert m.verified_job(api, pr, 1)
    assert not m.verified_job(api, pr, 2)
    browser['conclusion'] = 'skipped'
    assert not m.verified_job(api, pr, 1)
