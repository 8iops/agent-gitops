import pytest

from product.github_apps import owner_reconcile as r

q = r.q
SHA = "a" * 40
REV = "b" * 40
OID = "c" * 40
DIGEST = "f" * 64


@pytest.fixture
def repo(monkeypatch):
    monkeypatch.setattr(q, "REPO", "re8ch/demo")
    monkeypatch.setattr(q, "ROOT", "/repos/re8ch/demo")
    monkeypatch.setattr(q, "SCOPE", "re8ch/id-1")
    state = dict(issue=7, state="complete", agent="solaris", receipt=DIGEST, expires=900,
                 oid=OID, revision=REV, fence="d"*32, url=q.valid_issue(7))
    monkeypatch.setattr(q, "status", lambda api, n: state)
    monkeypatch.setattr(q, "head", lambda api, n: OID)
    issue = dict(number=7, html_url=state["url"], labels=[dict(name=r.LABEL), dict(name="bug")],
                 assignees=[])
    pr = dict(user=dict(login=r.BOT), number=8, created_at="2026-12-27T04:00:02Z",
              head=dict(ref="8i/repair-7", sha=SHA, repo=dict(full_name=q.REPO)),base=dict(ref="main"))
    event = dict(actor=dict(login=r.BOT), label=dict(name=r.LABEL),
                 event="labeled", created_at="2026-12-27T04:00:01Z")
    commit = dict(author=dict(login=r.BOT), sha=SHA, parents=[dict(sha=REV)],
                  commit=dict(verification=dict(verified=True),
                              message="8i solaris repair for #7\n\nReviewed patch SHA256 " + DIGEST))
    writes = []
    def api(method, route, body):
        assert route.startswith(q.ROOT)
        path = route[len(q.ROOT):].split("?")[0]
        if method == "DELETE":
            assert path == "/issues/7/labels/agent%3Aworking" and body is None
            writes.append(path)
            issue["labels"] = [dict(name="bug")]
            return
        assert method == "GET"
        return {"/issues":[issue, issue], "/issues/7":issue, "/issues/7/events":[event],
                "/pulls":[pr], "/commits/"+SHA:commit}[path]
    return api, state, issue, pr, event, commit, writes


def test_verified_once(repo):
    result = r.reconcile(repo[0])
    assert result["removed"] == [7] and not result["held"] and len(repo[-1]) == 1
    assert repo[2]["labels"] == [dict(name="bug")]
    assert not r.reconcile(repo[0])["removed"] and len(repo[-1]) == 1


@pytest.mark.parametrize("change", [
    lambda s,i,p,e,c: s.update(state="unconfirmed"),
    lambda s,i,p,e,c: s.update(oid=REV),
    lambda s,i,p,e,c: s.update(receipt="e"*64),
    lambda s,i,p,e,c: p["head"].update(ref="main"),
    lambda s,i,p,e,c: p["head"]["repo"].update(full_name="unknown/repo"),
    lambda s,i,p,e,c: p["user"].update(login="user"),
    lambda s,i,p,e,c: e["actor"].update(login="user"),
    lambda s,i,p,e,c: e.update(created_at="2026-12-27T05:00:00Z"),
    lambda s,i,p,e,c: i.update(assignees=[dict(login="human")]),
    lambda s,i,p,e,c: c["commit"]["verification"].update(verified=False),
    lambda s,i,p,e,c: c["parents"].append(dict(sha=SHA)),
    lambda s,i,p,e,c: c["author"].update(login="other"),
])
def test_refuse_unproven_cleanup(repo, change):
    change(*repo[1:-1])
    assert not r.reconcile(repo[0])["removed"] and not repo[-1]
