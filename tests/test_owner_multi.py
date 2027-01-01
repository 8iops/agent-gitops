from pathlib import Path
import json
import sys
from unittest.mock import Mock

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'runtime/agent-town'))
try:
    import owner_multi as multi
finally:
    sys.path.pop(0)


@pytest.fixture
def invoke(monkeypatch):
    monkeypatch.setenv('AGENT_TOWN_AGENT_REF', 'centurion-zenith')
    monkeypatch.setenv('CENTURION_MODEL_SOURCE', 'chatgpt-account')
    monkeypatch.setenv('CODEX_HOME', '/owner')
    mock = Mock()
    monkeypatch.setattr(multi.edits, '_invoke', mock)
    return mock


def turn(value, tokens=123):
    return json.dumps(value), tokens


def change(old='1', new='2', path='a.py'):
    return dict(path=path, old=old, new=new)


def patch(*changes):
    return dict(plan=['Fix the count and verify the boundary.'], changes=list(changes), tokens=123)


def test_distinct_turns_and_unmodified_snapshot(invoke, monkeypatch):
    sources = {'a.py': 'n = 1\n', 'tests/test_a.py': 'assert n\n', 'untouched.js': 'q()\n'}
    changes = [change(), change('assert n', 'assert n == 2', 'tests/test_a.py')]
    invoke.side_effect = [turn(dict(plan=['Solver only text'], changes=changes)),
                          turn(dict(approved=True, notes='Boundary covered'), 34)]
    task = '处理边界条件'
    solution = multi.solve(task, sources)
    assert solution['tokens'] == 123
    assert multi.apply(sources, solution) == {'a.py':'n = 2\n','tests/test_a.py':'assert n == 2\n'}
    assert sources['a.py'] == 'n = 1\n'
    monkeypatch.setenv('AGENT_TOWN_AGENT_REF', 'centurion-solaris')
    assert multi.review(task, sources, solution) == dict(approved=True, notes='Boundary covered', tokens=34)
    solve, review = [json.loads(c.args[0]) for c in invoke.call_args_list]
    assert 'original' not in solve and 'original' not in review
    proposal, verdict = [c.kwargs['schema'] for c in invoke.call_args_list]
    fragment = proposal['properties']['changes']['items']
    for schema, fields in [(proposal, ['plan', 'changes']), (fragment, ['path', 'old', 'new']),
                           (verdict, ['approved', 'notes'])]:
        assert schema['type'] == 'object' and schema['additionalProperties'] is False
        assert schema['required'] == fields == list(schema['properties'])
    assert verdict['properties']['approved'] == dict(type='boolean')
    assert solve['data'] == dict(task=task, sources=sources)
    assert review['data'] == dict(task=task, sources=sources, plan=['Solver only text'], changes=changes)
    assert 'Solver only text' in json.dumps(review)
    assert 'regression test' in solve['task'] and 'regression test' in review['task']


def test_nested_source_text_needs_one_json_encoding(invoke):
    old = 'query = """query { nodes { id } }"""\n'
    new = 'query = """query { nodes { id } pageInfo { endCursor } }"""\n' + r'return "\\n"' + '\n'
    invoke.return_value = turn(dict(plan=['Follow the cursor'], changes=[change(old, new)]))
    sources = {'a.py': old}
    assert multi.apply(sources, multi.solve('fix', sources)) == {'a.py': new}
    invoke.assert_called_once()


def test_arbitrary_lines_and_order():
    old = 'x\n' * 300
    new = 'y\n' * 650
    edits = patch(change('tail', 'end'), change(old, new), change('first', 'start'))
    assert multi.apply({'a.py':'first\n' + old + 'tail'}, edits) == {'a.py':'start\n' + new + 'end'}


@pytest.mark.parametrize('name', ['internal/cloud/io.go', 'internal/cloud/io_test.go',
                                   'scripts/lib.cjs', 'tests/workspaces.test.cjs',
                                   'pkg/sub/file.js', 'tests/test_one.py'])
def test_language_agnostic_and_crlf(name):
    assert multi.apply({name:'a\r\n1\r\n'}, patch(change(path=name))) == {name:'a\r\n2\r\n'}


@pytest.mark.parametrize('path', ['/tmp/a.py','../../a.py','d/../a.py','d/./a.py','d//a.py',
                                  'd/.git/hooks/post-checkout','a.py\x00','a.py\n','d\\f.py',
                                  'C:/a.py','.github/workflows/deploy.yml','a.pem','d/.env',
                                  'ssh/id_rsa','a/credentials.json','x%2fa','foo./x'])
def test_unsafe_sources_never_sent(invoke, path):
    with pytest.raises(multi.Rejected):
        multi.solve('fix', {path:'body'})
    invoke.assert_not_called()


@pytest.mark.parametrize('value', ['token := "dummy"', "const fakeToken = 'not-real'",
                                   '{"token":"test"}', 'TEST_TOKEN = "ok"', 'secret: "fake"',
                                   'Bearer ' + 'a'*18, 'ghp_' + 'x'*40, 'data\x00', 'a\u202eb'])
def test_secret_rejection_before_or_after_invoke(invoke, value):
    with pytest.raises(multi.Rejected) as err:
        multi.solve('fix', {'a.py':value})
    assert value not in str(err.value)
    invoke.assert_not_called()
    with pytest.raises(multi.Rejected):
        multi.apply({'a.py':'1'}, patch(change(new=value)))


def test_sensitive_boundary():
    with pytest.raises(multi.Rejected):
        multi.apply({'a.py':'tok1'}, patch(change(new='en = "bad"')))


@pytest.mark.parametrize('source,changes', [
    ('111', [change('11')]), ('aaa', [change()]), ('1', [change('', '2')]),
    ('1', [change(new='1')]), ('1', [change(path='other.py')]),
    ('10', [change('10'),change()]), ('1', [change(),change('2','3')]),
    ('1\n', [change('1\n','2\r\n')]), ('1\r\n', [change('1\r\n','2\n')]),
    ('1', [change(new='')]), ('1', [dict(change(), command='run')]),
    ('1', []), ('11', [change()])])
def test_bad_replacements(source, changes):
    with pytest.raises(multi.Rejected):
        multi.apply({'a.py':source}, patch(*changes))


@pytest.mark.parametrize('raw', [
    ('{"plan":', 1), ('{"plan":["a"],"plan":["b"],"changes":[{"path":"a.py","old":"1","new":"2"}]}', 1),
    turn(dict(new=json.dumps(dict(plan=['fix'], changes=[change()])))),
    ('{"new":"{}","new":"{}"}', 1), ('{"new":"invalid"}', 1),
    (json.dumps({'new':'{"changes":[],"changes":[]}'}), 1),
    turn(dict(changes=[change()], plan=['fix'], tokens=100)),
    turn(dict(changes=[change()], plan=['fix'], command='exec')),
    turn(dict(changes=[change()], plan=['fix']), None),
    turn(dict(changes=[change()], plan=['fix']), True)])
def test_no_model_metadata_or_retries(invoke, raw):
    invoke.return_value = raw
    with pytest.raises(multi.Rejected):
        multi.solve('fix', {'a.py':'1'})
    invoke.assert_called_once()


@pytest.mark.parametrize('verdict', [
    dict(approved='true', notes='n'), dict(approved=1, notes='n'), dict(approved=True, notes=''),
    dict(approved=True, notes='auth.json'), dict(approved=True, notes='ok', command='approve')])
def test_reviewer_cannot_override_protocol(invoke, verdict):
    invoke.return_value = turn(verdict)
    with pytest.raises(multi.Rejected):
        multi.review('fix', {'a.py':'1'}, patch(change()))


def test_negative_approval_and_no_duplicate_after_timeout(invoke):
    invoke.side_effect = [turn(dict(approved=False, notes='Regression missing')), TimeoutError('private')]
    assert multi.review('fix', {'a.py':'1'}, patch(change()))['approved'] is False
    with pytest.raises(multi.Unconfirmed) as err:
        multi.solve('fix', {'a.py':'1'})
    assert 'private' not in str(err.value)
    assert invoke.call_count == 2


def test_account_and_size_checks(invoke, monkeypatch):
    with pytest.raises(multi.Rejected):
        multi.solve('fix', {'a.py':'x'*multi.SOURCE_BYTES})
    monkeypatch.setenv('CENTURION_MODEL_SOURCE', 'litellm')
    with pytest.raises(multi.Rejected):
        multi.solve('fix', {'a.py':'1'})
    invoke.assert_not_called()


@pytest.mark.parametrize("sender", multi.worker_identity.WORKERS)
def test_solver_can_request_any_other_agent_or_work_alone(invoke, sender):
    for target in ("", *multi.worker_identity.WORKERS):
        invoke.return_value = turn(dict(plan=["Which contract defines the status?"],
                                        changes=[], evidencePeer=target))
        if target == sender:
            with pytest.raises(multi.Rejected):
                multi.solve("Check status", {"a.py": "pass"}, delegate_from=sender)
            continue
        result = multi.solve("Check status", {"a.py": "pass"}, delegate_from=sender)
        choices = invoke.call_args.kwargs["schema"]["properties"]["evidencePeer"]["enum"]
        assert sender not in choices and target in choices
        assert multi.deferred(result) and result["evidencePeer"] == target


def test_delegate_cannot_combine_changes_or_choose_unregistered_agent(invoke):
    for target, changes in [('unknown', []), ('nebula', [change()])]:
        invoke.return_value = turn(dict(plan=['Check boundary'], changes=changes, evidencePeer=target))
        with pytest.raises(multi.Rejected):
            multi.solve('Boundary', {'a.py': '1'}, delegate_from='zenith')


def test_delegate_schema_is_only_enabled_for_upgraded_orders(invoke):
    invoke.return_value = turn(dict(plan=['Complete'], changes=[change()], evidencePeer=''))
    result = multi.solve('Update', {'a.py': '1'}, delegate_from='aurora')
    assert 'evidencePeer' not in result
    invoke.return_value = turn(dict(plan=['Need evidence'], changes=[]))
    with pytest.raises(multi.Rejected):
        multi.solve('Check', {'a.py': '1'}, delegate_from='aurora')
    assert multi.deferred(multi.solve('Check', {'a.py': '1'}))


def evidence(fetch, available=('src/b.py',)):
    return {'app.yaml': 'a: 1\n'}, list(available), fetch


def need(path='src/b.py'):
    return [dict(path=path, find='')]


def test_solver_may_ask_for_files_once(invoke):
    fetch = Mock(return_value=({'src/b.py': '1'}, {}))
    final = dict(plan=['Fix'], changes=[change(path='src/b.py')], evidencePeer='')
    invoke.side_effect = [turn(dict(plan=['Missing b'], changes=[], evidencePeer='nebula', need=need()), 10),
                          turn(final, 5)]
    result = multi.solve('Fix', {'a.py': '1'}, delegate_from='zenith', evidence=evidence(fetch))
    assert result == dict(plan=['Fix'], changes=final['changes'], tokens=15)
    fetch.assert_called_once_with(need())
    first, second = [json.loads(c.args[0])['data'] for c in invoke.call_args_list]
    assert first['references'] == {'app.yaml': 'a: 1\n'} and first['available'] == ['src/b.py']
    assert 'available' not in second and second['sources'] == {'src/b.py': '1'}
    assert 'need' not in invoke.call_args.kwargs['schema']['properties']


def test_unlisted_files_cannot_be_asked_for(invoke):
    fetch = Mock(return_value=None)
    invoke.return_value = turn(dict(plan=['Missing'], changes=[], need=need('secrets/key.pem')))
    assert multi.deferred(multi.solve('Fix', {'a.py': '1'}, evidence=evidence(fetch)))
    fetch.assert_called_once_with([])
    invoke.assert_called_once()


def test_references_cannot_be_edited(invoke):
    invoke.return_value = turn(dict(plan=['Edit'], changes=[change('a: 1', 'a: 2', 'app.yaml')], need=[]))
    with pytest.raises(multi.Rejected):
        multi.solve('Fix', {'a.py': '1'}, evidence=evidence(Mock()))


def test_reviewer_may_ask_before_rejecting(invoke):
    fetch = Mock(return_value=({'a.py': '1'}, {'db.sql': 'select 1;'}))
    invoke.side_effect = [turn(dict(approved=False, notes='Need b', need=need())), turn(dict(approved=True, notes='ok'))]
    assert multi.review('Fix', {'a.py': '1'}, patch(change()), evidence=evidence(fetch))['approved'] is True
