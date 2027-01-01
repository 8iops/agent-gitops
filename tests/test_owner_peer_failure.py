import json
from unittest.mock import Mock

import pytest
from product.github_apps import multi_delivery as delivery

peer = delivery.peer
PRIVATE = 'private-marker-do-not-log'
ISSUE = {'number': 46}
ORDER = dict(issue=46, agent='zenith', fence='f'*32, revision='a'*40, task=PRIVATE)
SCOPE = 're8ch/id-1427102412'
SOURCE = 'internal/cloud/server.go'
TEST = 'internal/cloud/server_test.go'
SOLUTION = dict(tokens=3, plan=['fix'], changes=[
    dict(path=SOURCE, old='original', new='fixed'),
    dict(path=TEST, old='original', new='test')])


@pytest.fixture
def fixture(monkeypatch):
    def request(method, route, data):
        if method == 'GET':
            return dict(truncated=False, tree=[
                dict(path=path, mode='100644', size=9) for path in (SOURCE, TEST)])
        actor = 'solaris' if peer.coord_message.decode(data['body']).startswith(peer.REVIEW) else 'zenith'
        login, uid = peer.identity.account(actor)
        return dict(user=dict(login=login, id=uid, type='Bot'), body=data['body'])
    api = Mock(scope=SCOPE, root='/repos/' + PRIVATE, side_effect=request)
    monkeypatch.setattr(peer, 'live', Mock(return_value=(ORDER, None)))
    monkeypatch.setattr(peer, 'read_blob', lambda *_: 'original\n')
    monkeypatch.setattr(peer.model, 'solve', Mock(return_value=SOLUTION))
    return api


def receipt(capsys, home, phase, agent='zenith'):
    out = capsys.readouterr()
    assert not out.err
    assert all(secret not in out.out for secret in (PRIVATE, ORDER['fence'], str(home), SOURCE, SCOPE))
    data = json.loads(out.out)
    key = peer.digest([SCOPE, 46, agent, ORDER['fence']])
    assert data['key'] == key and data['phase'] == phase
    assert data['event'] == '8i-peer-failure-v1'
    assert data['file'] in ('owner_peer.py', 'owner_multi.py') and data['line'] > 0
    if data['reserved']:
        marker = home / ('.peer-' + key)
        assert marker.read_text() == out.out and marker.stat().st_mode & 0o777 == 0o600
    return data


def test_timeout_keeps_marker_and_does_not_pay_twice(fixture, tmp_path, capsys):
    peer.model.solve.side_effect = TimeoutError(PRIVATE)
    with pytest.raises(TimeoutError):
        peer.process(fixture, ISSUE, 'zenith', lambda: None, tmp_path)
    data = receipt(capsys, tmp_path, 'solve')
    assert data['reserved'] and data['error'] == 'TimeoutError'
    assert data['disposition'] == 'hold_reserved'
    peer.process(fixture, ISSUE, 'zenith', lambda: None, tmp_path)
    assert peer.model.solve.call_count == 1 and fixture.call_count == 1
    assert not capsys.readouterr().out


def test_bad_change_names_validator_not_generic_require(fixture, tmp_path, capsys):
    peer.model.solve.return_value = dict(SOLUTION, changes=[], plan=[])
    with pytest.raises(peer.model.Rejected):
        peer.process(fixture, ISSUE, 'zenith', lambda: None, tmp_path)
    data = receipt(capsys, tmp_path, 'validate_solution')
    assert data['file'] == 'owner_multi.py' and data['error'] == 'Rejected'


def test_review_class_is_allowlisted(fixture, tmp_path, capsys, monkeypatch):
    peer.live.return_value = ORDER, SOLUTION
    error = type(PRIVATE, (Exception,), {})
    monkeypatch.setattr(peer.model, 'review', Mock(side_effect=error(PRIVATE)))
    with pytest.raises(error):
        peer.process(fixture, ISSUE, 'solaris', lambda: None, tmp_path)
    assert receipt(capsys, tmp_path, 'review', 'solaris')['error'] == 'Exception'
    peer.model.solve.assert_not_called()


def test_preflight_failure_does_not_reserve(fixture, tmp_path, capsys):
    fixture.side_effect = KeyError(PRIVATE)
    with pytest.raises(KeyError):
        peer.process(fixture, ISSUE, 'zenith', lambda: None, tmp_path)
    data = receipt(capsys, tmp_path, 'tree')
    assert not data['reserved'] and data['disposition'] == 'inspect_input'
    assert not list(tmp_path.iterdir())
    peer.model.solve.assert_not_called()


def test_changed_claim_stays_fenced(fixture, tmp_path, capsys):
    peer.live.side_effect = [(ORDER, None), None]
    with pytest.raises(peer.model.Rejected):
        peer.process(fixture, ISSUE, 'zenith', lambda: None, tmp_path)
    assert receipt(capsys, tmp_path, 'recheck_claim')['reserved']
    assert fixture.call_count == 1


@pytest.mark.parametrize('phase', ['publish', 'verify_reply'])
def test_ambiguous_delivery_is_not_reposted(fixture, tmp_path, capsys, phase):
    read = fixture.side_effect
    def post(method, route, payload):
        if method == 'GET':
            return read(method, route, payload)
        if phase == 'publish':
            raise TimeoutError(PRIVATE)
        return dict(user=dict(login='zenith-of-8i[bot]',id=368899384,type='Bot'), body=PRIVATE)
    fixture.side_effect = post
    with pytest.raises((TimeoutError, peer.model.Rejected)):
        peer.process(fixture, ISSUE, 'zenith', lambda: None, tmp_path)
    assert receipt(capsys, tmp_path, phase)['disposition'] == 'reconcile_delivery'
    peer.process(fixture, ISSUE, 'zenith', lambda: None, tmp_path)
    assert fixture.call_count == 2 and peer.model.solve.call_count == 1


def test_success_retains_empty_fence(fixture, tmp_path, capsys):
    peer.process(fixture, ISSUE, 'zenith', lambda: None, tmp_path)
    marker, = tmp_path.glob('.peer-*')
    assert not marker.read_bytes()
    usage = json.loads((tmp_path / 'peer-usage.jsonl').read_text())
    assert usage['kind'] == 'solve' and usage['issue'] == 46 and 'tokens' in usage
    assert 'owner-peer 8i-solution-v1' in capsys.readouterr().out


def test_correction_keeps_original_reproduction_scope(fixture, tmp_path, monkeypatch):
    report = 'Collector accepts --collected-at not-a-date. Reject it in CLI and direct collect() calls.'
    feedback = dict(solution=dict(SOLUTION, changes=SOLUTION['changes'][:1]),
                    notes='Preserve valid timezone offsets.')
    order = dict(ORDER, task=report, feedback=feedback)
    peer.live.return_value = order, None
    peer.process(fixture, ISSUE, 'zenith', lambda: None, tmp_path)
    correction = peer.model.solve.call_args.args[0]
    assert 'Prove the query requests' not in correction
    assert 'GraphQL' not in correction
    assert json.loads(correction.splitlines()[-1]) == feedback

    peer.live.return_value = order, SOLUTION
    monkeypatch.setattr(peer.model, 'review', Mock(return_value=dict(tokens=1, approved=False,
                                                                    notes='Needs CLI coverage')))
    peer.process(fixture, ISSUE, 'solaris', lambda: None, tmp_path)
    for task in (correction, peer.model.review.call_args.args[0]):
        assert report in task
        assert 'original reproduction entry point' in task
        assert 'unrelated assertions' in task
