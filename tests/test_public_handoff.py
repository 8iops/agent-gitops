import base64
import io
import json
import uuid
import pytest
from product import public_handoff as p


def caller():
    subject = str(uuid.uuid4())
    claims = dict(sub=subject, iss='https://db-rw.re8ch.com/auth/v1', exp=4102444800)
    jwt = 'a.' + base64.urlsafe_b64encode(json.dumps(claims).encode()).decode() + '.b'
    return dict(pluginToken=jwt, identityToken='identity', commerceToken='identity', subject=subject)


def test_fixed_audiences(monkeypatch):
    cfg = caller()
    def exchange(target, token, body=None, session=None, key=None):
        if target == p.PLUGIN:
            assert token == cfg['pluginToken'] and session == 'one'
            data = {'tenantRef':'re8ch'} if body['params']['name'].startswith('tenant') else {
                'truncated':False, 'connections':[dict(state='Ready',agentIdentityRef='workload:town-test-courier')]}
            return dict(id=body['id'],jsonrpc='2.0', result={'structuredContent':data}),session
        assert token == 'identity'
        if target == p.CONTEXT:
            return dict(userId=cfg['subject'], activeTenantRef='re8ch', memberships=[
                dict(tenantRef='re8ch', status='active', role='owner')]), None
        return ({'id':cfg['subject']} if target == p.USER else {'ok':True}),None
    monkeypatch.setattr(p,'exchange',exchange)
    c=p.Caller(cfg,None,'town-test-courier')
    c.sid='one'
    assert c.identity()['subject']==cfg['subject']
    assert c.call('bifurcate_catalog_action',{})['ok']
    c.agent='town-test-scout'
    with pytest.raises(RuntimeError):
        c.identity()


@pytest.mark.parametrize('field', ['subject','commerceToken','pluginToken'])
def test_token_mismatch(field):
    cfg=caller()
    cfg[field]=str(uuid.uuid4())
    with pytest.raises(RuntimeError):
        p.Caller(cfg,None,'town-test-courier')


def test_sse():
    assert p.read_sse(io.BytesIO(b'data: {"method":"notice"}\n\ndata: {"id":"ok"}\n\n'),'ok')['id']=='ok'


@pytest.mark.parametrize('reason', ['revoked','unauthorized','timeout','unknown'])
def test_denial(monkeypatch,reason):
    c=p.Caller(caller(),None,'town-test-courier')
    def exchange(target, token, body, session):
        return dict(id=body['id'],jsonrpc='2.0',error={'data':{'reason':reason,'tool':'hc_echo_x'}}),None
    monkeypatch.setattr(p,'exchange',exchange)
    with pytest.raises(p.InvocationDenied if reason in ('revoked','unauthorized') else RuntimeError):
        c.call('hc_echo_x',{})


@pytest.mark.parametrize('case', ['subject', 'tenant', 'inactive', 'missing', 'member', 'duplicate', 'drift'])
def test_commerce_guard(monkeypatch, case):
    cfg = caller()
    c = p.Caller(cfg, None, 'town-test-host')
    member = dict(tenantRef='re8ch', status='active', role='admin')
    context = dict(userId=cfg['subject'], activeTenantRef='re8ch', memberships=[member])
    writes = []
    def exchange(target, token, body=None):
        assert token == cfg['identityToken']
        if target == p.CONTEXT:
            return context, None
        assert target == p.CATALOG
        writes.append(body)
        return {}, None
    monkeypatch.setattr(p, 'exchange', exchange)
    if case == 'drift':
        c.call('bifurcate_catalog_action', {'action':'validate'})
    if case == 'subject':
        context['userId'] = str(uuid.uuid4())
    elif case in ('tenant', 'drift'):
        context['activeTenantRef'] = 'other'
    elif case == 'inactive':
        member['status'] = 'suspended'
    elif case == 'member':
        member['role'] = 'member'
    elif case == 'missing':
        context['memberships'] = []
    else:
        context['memberships'].append(member)
    with pytest.raises(RuntimeError):
        c.call('bifurcate_catalog_action', {'action':'approve'})
    assert len(writes) == int(case == 'drift')
