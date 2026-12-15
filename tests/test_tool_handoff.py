import pytest
from product.tool_handoff import handoff


class Run:
    revision = 'r1'
    visible = False

    def __init__(self, name):
        self.name = name

    def payload(self, verb):
        return {'name': self.name}

    def accept(self, verb, result):
        return result == verb

    def withdrawable(self):
        return True

    def cleaned(self):
        return not self.visible


class Session:
    def __init__(self, who, state):
        self.who, self.state = who, state

    def identity(self):
        return dict(agent='town-test-'+self.who, subject=self.who,
                    session=self.who, organization='lab')

    def tools(self):
        return [r.name for r in self.state if r.visible]

    def call(self, name, args):
        r = self.state[0]
        if name == r.name:
            assert self.who == 'scout'
            return dict(nonce=args['nonce'], revision=r.revision)
        assert name == 'bifurcate_catalog_action'
        verb = args['action']
        assert self.who == ('courier' if verb in ('submit','request') else 'review')
        if verb in ('activate','withdraw'):
            r.visible = verb == 'activate'
        return verb

    def denied(self, name, args):
        return name not in self.tools()


@pytest.mark.parametrize('case', ['ok','shared','stale','cached','changed'])
def test_handoff(case):
    state = []
    def fixture(name):
        state.append(Run(name))
        return state[0]
    a, b, c = [Session(s, state) for s in ('courier','review','scout')]
    if case == 'shared':
        c = a
    if case == 'stale':
        c.call = lambda *_: {'nonce':'old'}
    if case == 'cached':
        c.denied = lambda *_: False
    if case == 'changed':
        original = c.identity
        c.identity = lambda: dict(original(), session='new') if state else original()
    if case == 'ok':
        assert handoff(a,b,c,fixture,0)['called']
    else:
        with pytest.raises(RuntimeError):
            handoff(a,b,c,fixture,0)
    assert not state or not state[0].visible
