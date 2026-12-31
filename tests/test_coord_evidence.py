import json
from pathlib import Path
import sys
from threading import Lock
from unittest.mock import Mock

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'runtime/agent-town'))
import coord_evidence as e
sys.path.pop(0)


def actor(pair):
    return dict(login=pair[0], id=pair[1], type='Bot')


def row(prefix, payload, who):
    return dict(body=prefix + json.dumps(payload), user=actor(who), created_at='t', updated_at='t')


@pytest.fixture
def defer(monkeypatch):
    target = 'org/app'
    url = 'https://github.com/' + target + '/issues/9'
    item = dict(number=9, state='open', title='Missing status', body='Expected result',
                html_url=url, updated_at='t')
    solution = dict(tokens=1, changes=[], plan=['Need status contract'])
    meta = dict(agent='zenith', issue=9, fence='a'*32)
    order = dict(meta, revision='b'*40, task=item['title']+'\n\n'+item['body'])
    state = dict(meta, decision='deferred', url=url, consumed=e.peer.digest(solution),
                 revision=order['revision'], task_sha256=e.peer.hashlib.sha256(order['task'].encode()).hexdigest())
    rows = [row(e.peer.ORDER, order, e.identity.ACTIONS),
            row(e.peer.SOLUTION, dict(meta, solution=solution), e.identity.account('zenith'))]
    api = Mock(root='/repos/'+target)
    def handle(method, route, data):
        if method == 'GET':
            return item
        return dict(data, user=actor(e.identity.account('solaris')), html_url=url+'#comment')
    api.side_effect = handle
    monkeypatch.setattr(e.scan, 'inventory', lambda:[(target, True), ('org/docs', True),
                                                      ('org/private', True), ('org/blocked', False)])
    def query(slug, *a, **kw):
        assert slug in (target,'org/docs','org/private')
        return dict(nameWithOwner=slug, visibility='PUBLIC' if slug=='org/docs' else 'PRIVATE',
                    pullRequests={'nodes':[dict(title='Contract', bodyText=slug, state='MERGED',
                                                 url='https://github.com/'+slug+'/pull/7')]})
    monkeypatch.setattr(e.portfolio, 'query', query)
    asks = Mock(side_effect=[dict(tokens=5, repositories=['org/docs','org/blocked','org/private']),
                             dict(tokens=6, text='Merged schema', sources=['https://github.com/org/docs/pull/7'])])
    monkeypatch.setattr(e.model,'_request', asks)
    return api, item, rows, state, asks


def test_verified_cross_repo_reply_and_no_new_fence_loop(tmp_path, defer):
    api, item, rows, state, asks = defer
    def run(agent='solaris'):
        e.respond(api, agent, Lock(), lambda:None, tmp_path, item, rows, state)
    run('zenith')
    assert not asks.called
    run()
    run()
    assert asks.call_count==2
    assert 'org/private' not in json.dumps(asks.call_args.args[2])
    assert 'org/blocked' not in json.dumps(asks.call_args_list[0].args[2])
    body=api.call_args.args[2]['body']
    assert "https://github.com/org/docs/pull/7" in e.coord_message.visible(body)
    body=e.coord_message.decode(body)
    value=json.loads(body[len(e.REPLY):])
    assert value['fence']==state['fence'] and value['issue']==9
    assert 'https://github.com/org/docs/pull/7' in value['evidence']
    path=next(tmp_path.glob('.evidence-*'))
    assert json.loads(path.read_text())['tokens']==11
    path.unlink()
    rows.append(row(e.REPLY,value,e.identity.account('solaris')))
    state.update(fence='c'*32)
    run()
    assert asks.call_count==2


def test_forged_defer_and_stale_issue(tmp_path, defer):
    api, item, rows, state, asks=defer
    rows[-1]['user']['id']+=1
    e.respond(api,'solaris',Lock(),lambda:None,tmp_path,item,rows,state)
    assert not asks.called
    rows[-1]['user']['id']-=1
    api.side_effect=lambda *a:dict(item, updated_at='new')
    e.respond(api,'solaris',Lock(),lambda:None,tmp_path,item,rows,state)
    assert api.call_count==1 and api.call_args.args[0]=='GET'


def test_chosen_peer_returns_cited_result_to_sender(tmp_path, defer):
    import owner_worker
    api, item, rows, state, asks = defer
    agent = 'aurora'
    payload = json.loads(rows[1]['body'].removeprefix(e.peer.SOLUTION))
    payload['solution']['evidencePeer'] = agent
    rows[1]['body'] = e.coord_message.encode(e.peer.SOLUTION, payload)
    assert 'Aurora' in e.coord_message.visible(rows[1]['body'])
    state.update(consumed=e.peer.digest(payload['solution']), multi=True,
                 state='unconfirmed', evidencePeer=agent)
    e.respond(api, 'solaris', Lock(), lambda: None, tmp_path, item, rows, state)
    e.respond(api, 'solaris', Lock(), lambda: None, tmp_path, item, rows,
              dict(state, evidencePeer='solaris'))
    assert not asks.called
    api.side_effect = lambda method, route, data: item if method == 'GET' else dict(
        data, user=actor(e.identity.account(agent)), html_url=state['url']+'#answer')
    e.respond(api, agent, Lock(), lambda: None, tmp_path, item, rows, state)
    result = api.call_args.args[2]['body']
    assert 'https://github.com/org/docs/pull/7' in e.coord_message.visible(result)
    answer = dict(user=actor(e.identity.account(agent)), body=result, created_at='t', updated_at='t')
    assert owner_worker.reply_key(state, [answer])
    assert not owner_worker.reply_key(state, [dict(answer, updated_at='edited')])
    assert not owner_worker.reply_key(dict(state, fence='c'*32), [answer])
