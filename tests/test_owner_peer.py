import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys

import pytest
from product.github_apps import multi_delivery as delivery
from owner_edits import Rejected

p = delivery.peer
meta = dict(issue=1, agent='zenith', fence='d'*32)
order = dict(meta, revision='a'*40, task='Fix counter')
solution = dict(tokens=10, plan=['Fix count','Test count'], changes=[
    dict(path='scripts/counter.py', old='n=0', new='n=1'),
    dict(path='tests/test_dataset.py', old='# Test', new=('# Test\n'+'assert True\n'*80).rstrip())])
review = dict(meta, reviewer='solaris', digest=p.digest(solution),
              review=dict(tokens=5, approved=True, notes='checked'))
state = dict(order, task_sha256=hashlib.sha256(b'Fix counter').hexdigest())


def test_replay(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    subprocess.run(['git','init','-q'], check=True)
    for change in solution['changes']:
        file = Path(change['path'])
        file.parent.mkdir()
        file.write_text(change['old']+'\n')
    subprocess.run(['git','add','.'], check=True)
    subprocess.run(['git','-c','user.name=Example','-c','user.email=a@example.org',
                    'commit','-qm','base'], check=True)
    revision = subprocess.check_output(['git','rev-parse','HEAD'], text=True).strip()
    monkeypatch.setenv('OWNER_PEER','1')
    for component in [delivery.q,delivery.pub]:
        monkeypatch.setattr(component,'SCOPE','re8ch/id-1461281689')
    result = dict(order=dict(order, revision=revision), solution=solution, verdict=review)
    job, patch = delivery.prepare(result, 'zenith', revision)
    assert patch.count(b'diff --git') == 2 and patch.count(b'+assert True') == 80
    assert not subprocess.check_output(['git','diff'])
    for bad in [dict(review,reviewer='zenith'),dict(review,digest='0'*64),
                dict(review,review=dict(review['review'],approved=False))]:
        with pytest.raises(Rejected):
            delivery.prepare(dict(result,verdict=bad),'zenith',revision)


def test_receipts():
    def row(prefix, obj, login):
        return dict(user=dict(type='Bot',login=login[0],id=login[1]), body=prefix+json.dumps(obj),
                    created_at='t', updated_at='t')
    rows = [row(p.ORDER, order,p.identity.ACTIONS),row(p.SOLUTION,dict(meta,solution=solution),p.identity.account('zenith')),
            row(p.REVIEW, review,p.identity.account('solaris'))]
    assert p.read(rows,state) == (order,solution,review)
    for actor in [dict(login='solaris-of-8i[bot]', id=368899384, type='Bot'),
                  dict(login='zenith-of-8i[bot]', id=368899384, type='Bot'),
                  dict(login='8i-agent[bot]', id=368531144, type='Bot')]:
        assert p.read(rows[:2]+[dict(rows[2], user=actor)], state)[2] is None
    for invalid in [rows+rows,rows[::-1], rows[1:]]:
        with pytest.raises(Rejected):
            p.read(invalid,state)


def test_deny_infra():
    for scope in p.PRODUCTS:
        for path in ['.github/workflows/test.yml','scripts/deploy.py','../tests/test_dataset.py']:
            assert not p.allowed(scope,path)


def test_history_uses_only_merged_related_examples(monkeypatch):
    from product.github_apps.owner_history import examples
    monkeypatch.setattr(delivery.q,'SCOPE','re8ch/id-1461281689')
    def api(method, url, data):
        if '/files?' in url:
            return [dict(filename='scripts/collect.py'),dict(filename='.github/workflows/publish.yml')]
        if '/reviews?' in url:
            return [dict(state='CHANGES_REQUESTED')]
        return [dict(merged_at=m,user=dict(login=a),title='Improve dataset',number=i,body='## Outcome\nPreserve source facts')
                for i,(m,a) in enumerate([(None,'Woomou'),('now','other'),('now','Woomou')])]
    rows = examples(api,'dataset correction')
    assert len(rows)==1 and rows[0]['pr']==2 and rows[0]['requested_changes']==1
    assert rows[0]['outcome']=='Preserve source facts'
    assert rows[0]['files']==['scripts/collect.py']


def test_one_revision_only():
    from product.github_apps.peer_revision import rejected
    import time
    verdict = dict(review,review=dict(review['review'], approved=False))
    result = dict(order=order,solution=solution,verdict=verdict)
    claim = dict(state,state='unconfirmed',multi=True,expires=int(time.time()),consumed=p.digest(result))
    assert rejected(claim,result)
    assert not rejected(dict(claim,round=2),result)
    assert not rejected(dict(claim,consumed='0'*64),result)
    assert not rejected(dict(claim,expires=0),result)
    with pytest.raises(Rejected):
        p.distinct(dict(order,feedback=dict(solution=solution)),solution)


def test_comfy_catalog_is_evidence_not_an_edit_target():
    scope = 're8ch/id-1427102412'
    catalog = 'internal/cloud/catalog.go'
    impl = 'internal/cloud/server.go'
    test = 'internal/cloud/server_test.go'
    sources = {catalog: 'package cloud\n', impl: 'package cloud\n', test: 'package cloud\n'}
    paths = [*sources, 'internal/cloud/Catalog.go', 'internal/cloud/auth.go']
    assert set(p.context(scope, paths, 'Catalog cancellation failure')) == set(sources)
    assert not p.allowed(scope, catalog)
    assert not p.permitted(scope, catalog)
    assert catalog in p.context('re8ch/id-1386797500', paths, 'Catalog')
    assert catalog in p.context('re8ch/id-1461281689', paths, 'Catalog')
    changes = [dict(path=path, old='package cloud', new='package cloud // edited')
               for path in (impl, test, catalog)]
    proposal = dict(tokens=1, plan=['Fix and test'], changes=changes[:2])
    assert set(p.checked(sources, proposal)) == {impl, test}
    with pytest.raises(Rejected):
        p.checked(sources, dict(proposal, changes=changes))


@pytest.mark.parametrize("status,count", [("CLOSED", 0), ("OPEN", 1)])
def test_late_link_stops_peer_before_work(status, count):
    from unittest.mock import Mock
    issue = dict(number=1, html_url="https://github.com/re8ch/example/issues/1")
    claim = dict(issue=1, url=issue["html_url"], multi=True, state="unconfirmed", expires=2**40)
    item = dict(url=claim["url"], state=status, closedByPullRequestsReferences=dict(totalCount=count))
    api = Mock(root="/repos/re8ch/example", side_effect=[
        dict(object=dict(sha="a"*40)), dict(message="8i owner queue v1\n"+json.dumps(claim)),
        dict(data=dict(repository=dict(issue=item)))])
    assert p.live(api, issue) is None
    assert api.call_args.args[:2] == ("POST", "/graphql")


def test_mobile_operations_scope():
    scope = 're8ch/id-1482162258'
    assert p.allowed(scope, 'agent/operations.js')
    assert not p.test_file('agent/operations.js')
    assert p.allowed(scope, 'test/agent-client.test.js')
    assert p.test_file('test/agent-client.test.js')
    for path in ('agent/client.js', 'test/agent-clientXtest.js', 'gateway/server.js',
                 'scripts/resolve-workload.mjs'):
        assert p.allowed(scope, path)
    for path in ('test/../agent/operations.js', '.github/workflows/test.yml', 'secrets/key.js'):
        assert not p.allowed(scope, path)


def test_large_tree_keeps_referenced_source_and_reviewed_changes(monkeypatch):
    scope = 're8ch/id-1427102412'
    files = {'aa/large.py': {'size': 10000}, 'src/target.ts': {'size': 4},
             'src/target.test.ts': {'size': 4}, 'secrets/key.js': {'size': 4}}
    monkeypatch.setattr(p.model, 'SOURCE_BYTES', 70)
    def read(path):
        assert path.startswith('src/')
        return 'text'
    for solution in (None, {'changes': [{'path': 'src/target.ts'}]}):
        got = p.select_sources(scope, files, 'src/target.ts', solution, read)
        assert set(got) == {'src/target.ts', 'src/target.test.ts'}


def test_verified_blob_on_pinned_tree():
    import base64, hashlib
    raw = b'content'
    oid = hashlib.sha1(b'blob 7\0' + raw).hexdigest()
    def api(method, route, data):
        assert method == 'GET' and route == api.root + '/git/blobs/' + oid
        return dict(sha=oid, encoding='base64', content=base64.b64encode(raw).decode())
    api.root = '/repos/sample/app'
    entry = dict(type='blob', mode='100644', size=7, sha=oid)
    assert p.read_blob(api, entry) == 'content'
    raw = b'changed'
    with pytest.raises(ValueError):
        p.read_blob(api, entry)


SCOPE = 're8ch/id-1427102412'


def gather(files, task='Fix counter', need=(), solution=None):
    sizes = {path: dict(size=len(text.encode())) for path, text in files.items()}
    return p.gather(SCOPE, sizes, task, solution, files.__getitem__, need)


def test_configuration_is_evidence_and_never_editable():
    files = {'src/a.py': 'n = 1\n', 'db/ledger.sql': 'select 1;\n', '.github/workflows/publish.yml': 'on: push\n',
             'releases/app/resources.yaml': 'limit: 6GB\n', 'scripts/run.sh': 'true\n',
             'secrets/app.yaml': 'a: b\n', 'dist/app.yaml': 'a: b\n', 'config/auth.yaml': 'a: b\n'}
    sources, references, available = gather(files)
    assert set(sources) == {'src/a.py'} and available == []
    assert set(references) == {'db/ledger.sql', '.github/workflows/publish.yml',
                               'releases/app/resources.yaml', 'scripts/run.sh'}
    for path in references:
        assert not p.allowed(SCOPE, path)
        with pytest.raises(Rejected):
            p.checked(sources, dict(tokens=1, plan=['x'], changes=[dict(path=path, old='a', new='b')]))


def test_matching_file_is_supplied_with_lines_withheld():
    code = 'start()\nconst session = {access_token: token.access_token}\nredirect()\n'
    sources, references, _ = gather({'src/navigator.js': code, 'src/a.js': 'a()\n'})
    assert set(sources) == {'src/a.js'}
    assert references == {'src/navigator.js': 'start()\n[withheld]\nredirect()\n'}


@pytest.mark.parametrize('text', [
    'apiVersion: v1\nkind: Secret\ndata:\n  value: aHVudGVyMg==\n', 'password: hunter2\n', 'DB_PASSWORD=hunter2\n',
    '- name: DB_PASSWORD\n  value: hunter2\n', 'token: |\n  hunter2\n  more\n', 'run --password hunter2\n',
    "create role a password 'hunter2';\n", 'x: ' + 'aB3' * 20 + '\n', 'url: postgres://a:hunter2@db/x\n',
    '{"kind": "Secret", "data": {"v": "aHVudGVyMg=="}}\n', 'clientSecret: hunter2\n',
    '-----BEGIN RSA PRIVATE KEY-----\nhunter2\n-----END RSA PRIVATE KEY-----\n', 'x: glpat-hunter2\n'])
def test_configuration_credentials_are_withheld(text):
    shown = p.model.withhold('keep: 1\n---\n' + text + '---\nlast: 2\n', True)
    assert 'keep: 1' in shown and 'last: 2' in shown and '[withheld]' in shown
    assert not any(value in shown for value in ('hunter2', 'aHVudGVyMg', 'aB3aB3'))


def test_digests_stay_visible():
    text = 'image: example/app@sha256:' + 'a1' * 32 + '\n'
    assert p.model.withhold(text, True) == text


def test_large_file_is_cut_to_what_the_issue_names():
    lines = ['item%d: %s' % (i, 'x' * 30) for i in range(5000)]
    lines[3000] = 'maxUsedSpace: 6GB'
    files = {'app/resources.yaml': '\n'.join(lines)}
    _, references, _ = gather(files, 'Cap maxUsedSpace')
    shown = references['app/resources.yaml']
    assert 'maxUsedSpace: 6GB' in shown and '[line 2971]' in shown and len(shown) < p.EXCERPT_BYTES * 1.1
    _, references, _ = gather(files, 'Other', [dict(path='app/resources.yaml', find='maxUsedSpace')])
    assert 'maxUsedSpace: 6GB' in references['app/resources.yaml']


def test_left_out_files_are_named_and_can_be_asked_for(monkeypatch):
    monkeypatch.setattr(p.model, 'SOURCE_BYTES', 3000)
    files = {'src/file%d.py' % i: 'x = %d\n' % i + '#' * 900 + '\n' for i in range(6)}
    sources, _, available = gather(files)
    assert set(sources) | set(available) == set(files) and available
    wanted = available[-1]
    sources, _, _ = gather(files, need=[dict(path=wanted, find='')])
    assert wanted in sources


def test_reviewed_changes_stay_in_sources():
    changes = [dict(path='src/a.py'), dict(path='tests/test_a.py')]
    files = {'src/a.py': 'n\n', 'tests/test_a.py': 't\n', 'app/big.yaml': 'a: 1\n' * 20000}
    sources, _, _ = gather(files, solution=dict(changes=changes))
    assert {'src/a.py', 'tests/test_a.py'} <= set(sources)
