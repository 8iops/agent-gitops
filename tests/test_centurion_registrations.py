"""A full organization installation should never become a full writer polling loop."""
import hashlib
import json
from pathlib import Path
from threading import Lock
from unittest.mock import Mock

import pytest
from product.github_apps import centurion as broker


@pytest.fixture
def registration(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / 'runtime/agent-town'))
    import owner_wake
    app = "zenith-of-8i"
    install = dict(id=7, app_id=broker.CATALOG["apps"][app]["id"], suspended_at=None,
                   account=dict(type="Organization", id=3, login="org"),
                   permissions={"contents": "write", "issues": "write", "administration": "write"})
    template = b"github.repository == '@repository@'\n"
    monkeypatch.setattr(owner_wake, "TEMPLATES", {hashlib.sha256(template).hexdigest()})
    def file(n):
        data = template.replace(b"@repository@", f'org/r{n}'.encode())
        if n == 101:
            data += b"do-not-expose"
        return dict(oid=hashlib.sha1(b'blob %d\0' % len(data) + data).hexdigest(),
                    text=data.decode(), isTruncated=n == 15, isBinary=False)

    class App:
        minted = []
        revoked = []
        overrides = {}
        full = False
        queried = []
        fail = False
        def auth(self, method, path, payload):
            if method == "GET":
                return [install]
            assert method == "POST" and path == "/app/installations/7/access_tokens"
            assert payload == {"permissions":{"metadata":"read", "contents":"read"}}
            self.minted.append(7)
            return {"token": "private-value"}

        def call(self, method, path, payload):
            if method == "DELETE":
                assert path == "/installation/token"
                self.revoked.append(7)
                return
            if path.startswith('/installation/repositories?'):
                start = (int(path.split('page=')[-1])-1)*100
                return dict(total_count=225, repositories=[
                    dict(owner=dict(id=3), id=i, full_name=f'org/r{i}', node_id=f'r{i}')
                    for i in range(start+1, min(225,start+100)+1)])
            if method == "POST":
                assert path == '/graphql'
                assert 'oid text isTruncated isBinary' in payload['query']
                ids = payload['variables']['ids']
                self.queried.append(len(ids))
                if self.fail:
                    return dict(errors=[dict(message='permission denied')],data=dict(nodes=[]))
                return dict(data=dict(nodes=[dict(
                    databaseId=int(i[1:]), id=i, nameWithOwner="org/"+i,
                    object=self.overrides.get(i, file(int(i[1:])))
                    if self.full or i in ('r101','r225','r15') else None)
                    for i in ids]))
            raise AssertionError("Discovery must not issue per-repository contents requests")

        def run(self):
            return broker._discover(self.auth, {3}, app)
    db = App()
    monkeypatch.setattr(broker, 'github_api', lambda token: db.call)
    return db


def test_full_installation_uses_one_ephemeral_reader_and_only_approved_workers(registration, tmp_path):
    import coord_scopes
    result = registration.run()
    assert registration.queried == [100,100,25]
    assert registration.minted == registration.revoked == [7]
    active = coord_scopes.inventory(tmp_path, result)
    assert coord_scopes.catalog(active) == {'org/id-225':'org/r225'}
    report = json.loads((tmp_path / coord_scopes.REPORT).read_bytes())
    assert len(report['missing']) == 224
    assert report['missing']['org/id-101']['reason'] == 'unverified'
    assert report['missing']['org/id-15']['reason'] == 'unavailable'
    assert report['missing']['org/id-1']['reason'] == 'missing'
    assert not (tmp_path / '.grant-requests').exists()
    for secret in ('private-value', 'content', 'administration', 'do-not-expose'):
        assert secret not in json.dumps([result, report])


def test_partial_inventory_revokes_reader_without_publishing(registration):
    registration.fail = True
    with pytest.raises(ValueError):
        registration.run()
    assert registration.minted == registration.revoked == [7]


def test_bulk_misses_stay_private_explicit_selection_still_checks(registration, tmp_path, monkeypatch):
    import coord_scopes
    import coord_follow
    import scan_runtime
    coord_scopes.inventory(tmp_path, registration.run())
    folder = tmp_path / '.grant-requests'
    scan_runtime.private_directory(folder)
    for slug in ('org/r1', 'org/r2'):
        scan_runtime.save(folder/(scan_runtime.fingerprint(slug)+'.json'),
                          dict(agent='zenith', repository=slug, reason='workflow'))
    scan_runtime.save(tmp_path / '.portfolio-selected.json', ['org/r1'])
    inspect = Mock(return_value=(None,None,None))
    monkeypatch.setattr(coord_follow,'inspect',inspect)
    lookup = Mock()
    folder.chmod(0o2770)  # What a volume mount with fsGroup leaves behind.
    coord_follow.follow(tmp_path, 'zenith', lookup, Lock(), Mock())
    inspect.assert_called_once_with('org/r1', lookup)


def test_all_registered_repositories_require_only_three_batch_queries(registration):
    registration.full = True
    result = registration.run()
    assert len(result['approved']) == 223
    assert len(result['missing']) == 2
    assert registration.queried == [100, 100, 25]
    assert registration.minted == registration.revoked == [7]


@pytest.mark.parametrize('changes, reason', [
    ({'oid': '0' * 40}, 'unverified'),
    ({'text': None}, 'unavailable'),
    ({'text': 'wrong bytes'}, 'unverified'),
    ({'isBinary': True}, 'unverified'),
    ({'isTruncated': True}, 'unavailable'),
])
def test_incomplete_or_spoofed_inline_blob_does_not_register(registration, changes, reason):
    data = b"github.repository == 'org/r225'\n"
    blob = dict(oid=hashlib.sha1(b'blob %d\0' % len(data) + data).hexdigest(),
                text=data.decode(), isTruncated=False, isBinary=False)
    registration.overrides['r225'] = {**blob, **changes}
    result = registration.run()
    assert not result['approved']
    assert [r['reason'] for r in result['missing'] if r['scope'] == 'org/id-225'] == [reason]
    assert registration.minted == registration.revoked == [7]
