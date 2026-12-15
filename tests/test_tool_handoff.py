import pytest
from product.tool_handoff import handoff, InvocationDenied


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
            if not r.visible and not getattr(self, 'cached', False):
                raise InvocationDenied()
            return dict(nonce=args['nonce'], revision=r.revision)
        assert name == 'bifurcate_catalog_action'
        verb = args['action']
        assert self.who == ('courier' if verb in ('submit','request') else 'review')
        if verb in ('activate','withdraw'):
            r.visible = verb == 'activate'
        return verb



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
        c.cached = True
    if case == 'changed':
        original = c.identity
        c.identity = lambda: dict(original(), session='new') if state else original()
    if case == 'ok':
        assert handoff(a,b,c,fixture)['called']
    else:
        with pytest.raises(RuntimeError):
            handoff(a,b,c,fixture)
    assert not state or not state[0].visible


@pytest.mark.parametrize('phase', ['activation', 'withdrawal', 'network', 'trace'])
def test_deadlines_and_cached_calls(monkeypatch, phase):
    from product import tool_handoff
    clock = [0.]
    monkeypatch.setattr(tool_handoff.time, 'monotonic', lambda: clock[0])
    state, trace = [], []

    def fixture(name):
        state.append(Run(name))
        return state[0]

    class Scout(Session):
        def tools(self):
            if state:
                trace.append('list')
                when = 'activation' if state[0].visible else 'withdrawal'
                if phase == when:
                    clock[0] += 5.001
            return super().tools()

        def call(self, name, args):
            trace.append('invoke')
            if phase == 'network' and not state[0].visible:
                raise TimeoutError
            return super().call(name, args)

    args = (Session('courier', state), Session('review', state),
            Scout('scout', state), fixture)
    if phase == 'trace':
        assert handoff(*args)['revoked']
        assert trace == ['list', 'invoke', 'invoke', 'list', 'invoke']
    else:
        with pytest.raises(TimeoutError if phase == 'network' else RuntimeError):
            handoff(*args)
    assert not state[0].visible
