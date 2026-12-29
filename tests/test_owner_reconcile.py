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


@pytest.fixture
def central(repo, monkeypatch):
    from product.github_apps import owner_handoff as h
    import hashlib
    api, state, issue, pr, event, commit, writes = repo
    state.pop('receipt')
    commit['files'] = [dict(filename='main.go'), dict(filename='main_test.go')]
    state.update(multi=True, state="unconfirmed", run="123", consumed="d"*64,
                 task_sha256=hashlib.sha256(b"Title\n\nTest").hexdigest(),
                 handoff=dict(head=SHA, digest=DIGEST, attempt="1"))
    state["summary"] = "Reject invalid dates."
    state["binding"] = h.binding(state)
    issue.update(title="Title", body="Test", locked=False)
    pr.update(title='8i solaris repair for #7', user=dict(login='solaris-of-8i[bot]', id=368899376, type='Bot'),
              draft=True, state='open',
              body="Reject invalid dates.\n\nUpdated `main.go`.\n\nRegression coverage in `main_test.go`.\n\nRefs #7")
    pr["base"].update(repo=dict(full_name=q.REPO))
    monkeypatch.setenv("OWNER_PEER","1")
    monkeypatch.setattr(q, "require_trusted_workflow", lambda:None)
    def advance(api, old, updated):
        assert old["oid"] == OID
        state.update(updated)
        return state
    monkeypatch.setattr(q, "advance", advance)
    return repo


def test_collect_once(central):
    from product.github_apps import owner_handoff as h
    h.collect(central[0])
    assert central[1]['state']=='complete' and central[1]['receipt']==DIGEST
    h.collect(central[0])
    assert r.reconcile(central[0])['removed']==[7]


@pytest.mark.parametrize('change',[
    lambda s,i,p,e,c:p.update(body='other'),
    lambda s,i,p,e,c:p.update(draft=None),
    lambda s,i,p,e,c:p.update(state='closed'),
    lambda s,i,p,e,c:p['user'].update(id=33),
    lambda s,i,p,e,c:p['user'].update(login=r.BOT),
    lambda s,i,p,e,c:p['base']['repo'].update(full_name='elsewhere'),
    lambda s,i,p,e,c:s['handoff'].update(head=REV),
    lambda s,i,p,e,c:s['handoff'].update(attempt='2'),
    lambda s,i,p,e,c:s.update(run='999'),
    lambda s,i,p,e,c:s.update(summary='Other'),
    lambda s,i,p,e,c:c['files'][0].update(filename='other.go'),
    lambda s,i,p,e,c:s['handoff'].update(digest='e'*64),
    lambda s,i,p,e,c:c['commit']['verification'].update(verified=False),
    lambda s,i,p,e,c:i.update(title='edited'),
    lambda s,i,p,e,c:i.update(locked=True),
])
def test_reject_drift(central,change):
    from product.github_apps import owner_handoff as h
    change(*central[1:-1])
    h.collect(central[0])
    assert central[1]['state']=='unconfirmed' and not central[-1]


@pytest.mark.parametrize('plan', [['Reject invalid dates.'], ['超长摘要'*1000]])
def test_receipt_requires_live_fence(central,tmp_path,monkeypatch,plan):
    from product.github_apps import owner_handoff as h, repair_publish
    state=central[1]
    state.pop("handoff")
    state['consumed']="d"*64
    out=tmp_path/'out'
    for key,val in dict(OWNER_CENTRAL="1",GITHUB_REF_PROTECTED="true",GITHUB_SHA=REV,
                        GITHUB_RUN_ID="123",GITHUB_RUN_ATTEMPT="1",TESTED_DIGEST=DIGEST,
                        GITHUB_OUTPUT=str(out)).items():
        monkeypatch.setenv(key,val)
    job=repair_publish.Job(7,"solaris",REV,DIGEST)
    h.record(central[0],state,job,SHA,plan)
    assert state['binding'] == h.binding(state)
    assert state['summary'] == ('Reject invalid dates.' if len(plan[0]) < 100 else '')
    assert out.read_text()==f"receipt=8i-receipt-v1 7 {SHA} {DIGEST} "+state["fence"]+"\n"
    with pytest.raises(ValueError):
        h.record(central[0],state,job,SHA,plan)


def test_collect_ready_does_not_redraft(central):
    from product.github_apps import owner_handoff as h
    api, state, _, pr, _, _, writes = central
    pr["draft"] = False
    h.collect(api)
    h.collect(api)
    assert state["state"] == "complete" and state["receipt"] == DIGEST
    assert pr["draft"] is False and not writes


@pytest.fixture
def late(central, monkeypatch):
    from product.github_apps import multi_queue as queue, owner_handoff as h
    api, state, _, _, _, _, writes = central
    state.update(consumed_at=5000, consumed="1"*64, round=2)
    monkeypatch.setattr(h.time, "time", lambda: 7000)
    monkeypatch.setenv("GITHUB_SHA", REV)
    monkeypatch.setenv("GITHUB_REF_PROTECTED", "true")
    monkeypatch.setenv("OWNER_CENTRAL", "1")
    monkeypatch.setattr(queue, "valid", lambda api, state: True)
    def wrapped(method, route, body):
        assert method == "GET"
        if "/pulls?" in route:
            return []
        if route.endswith("/git/ref/heads/8i/repair-7"):
            return {"object": {"sha": SHA}}
        return api(method, route, body)
    def advance(api, old, updated):
        writes.append(updated)
        state.update(updated)
        return state
    monkeypatch.setattr(q, "advance", advance)
    return wrapped, state, writes


def test_reconfirm_only_once(late):
    from product.github_apps import owner_handoff as h
    api, state, writes = late
    original = dict(state)
    h.collect(api)
    h.collect(api)
    assert writes == [dict(original, reconfirmed_at=7000)]
    assert state["consumed_at"] == 5000 and state["round"] == 2
    assert state["state"] == "unconfirmed"


@pytest.mark.parametrize("cause", ["early", "expired", "branch", "review", "fence", "disabled", "manual", "deleted"])
def test_no_reconfirm_after_drift(late, monkeypatch, cause):
    from product.github_apps import multi_queue as queue, owner_handoff as h
    api, state, writes = late
    if cause == "early":
        state["consumed_at"] = 5201
    elif cause == "expired":
        state["consumed_at"] = 1600
    elif cause == "branch":
        state["handoff"]["head"] = REV
    elif cause == "review":
        monkeypatch.setattr(queue, "valid", lambda *args: False)
    elif cause == "fence":
        state["oid"] = REV
    elif cause == "disabled":
        monkeypatch.delenv("OWNER_CENTRAL")
    def guarded(method, route, data):
        if cause == "manual" and "/pulls?" in route:
            return [{}, {}]
        if cause == "deleted" and "/git/ref/heads/8i/repair-" in route:
            raise RuntimeError("GitHub GET failed (404)")
        return api(method, route, data)
    h.collect(guarded)
    assert not writes
