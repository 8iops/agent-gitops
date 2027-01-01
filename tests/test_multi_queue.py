"""No network. Exercise the per-repository slot and per-Issue claim together."""
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
from threading import Barrier, Lock

import pytest

from product.github_apps import multi_queue as m

q = m.q
REV = "a" * 40


@pytest.fixture(autouse=True)
def product(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "runtime/agent-town"))
    monkeypatch.setattr(q, "REPO", "re8ch/example")
    monkeypatch.setattr(q, "ROOT", "/repos/re8ch/example")
    monkeypatch.setattr(q, "SCOPE", "re8ch/id-123")
    monkeypatch.setattr(q, "PROJECT", "8i:product")


def issue(n):
    return dict(id=n+100, number=n, title="Incorrect parser output", html_url=q.valid_issue(n),
                body="Fails on null entries. Preserve existing entries.", state="open",
                labels=[], user=dict(login="maint", type="User", id=4), assignees=[])


class Repo:
    def __init__(self):
        self.items = {1: issue(1)}
        self.role = "maintain"
        self.rev = REV
        self.prs = 0
        self.timeline = []
        self.refs = {}
        self.objects = {REV: dict(tree=dict(sha="b"*40))}
        self.lock = Lock()
        self.comments = []
        self.barrier = None
        self.timeout = False

    def __call__(self, method, path, body):
        if path == "/graphql":
            n = body["variables"]["number"]
            slot = self.objects.get(self.refs.get(m.SLOT))
            return dict(data=dict(repository=dict(ref=dict(target=slot), defaultBranchRef=dict(
                name=getattr(self, "default_branch", "main"), target=dict(oid=self.rev)), issue=dict(
                    state=self.items[n]["state"].upper(), url=q.valid_issue(n), lastEditedAt=None,
                    assignees=dict(totalCount=0), closedByPullRequestsReferences=dict(totalCount=self.prs if n == 1 else 0)))))
        assert path.startswith(q.ROOT)
        route = path.split("?")[0][len(q.ROOT):]
        if route == "/issues":
            return list(self.items.values())
        if route.startswith("/issues/"):
            n = int(route.split("/")[2])
            if route.endswith("/timeline"):
                return self.timeline
            if route.endswith("/labels"):
                assert body == {"labels": ["agent:working"]}
                self.items[n]["labels"].append(dict(name="agent:working"))
                return
            if route.endswith("/comments"):
                self.comments.append(body["body"])
                if self.timeout:
                    raise TimeoutError()
                return dict(user=dict(login="github-actions[bot]"), body=body["body"])
            return self.items[n]
        if route == "/collaborators/maint/permission":
            return dict(role_name=self.role, user=dict(id=4))
        if route == "/git/matching-refs/heads/8i-claims/":
            return [dict(ref="refs/"+r) for r in self.refs if r.startswith("heads/8i-claims/")]
        if route.startswith("/git/ref/"):
            key = route.removeprefix("/git/ref/")
            if key not in self.refs:
                raise RuntimeError("GitHub GET failed (404)")
            return dict(ref="refs/"+key, object=dict(type="commit", sha=self.refs[key]))
        if route.startswith("/git/commits/"):
            return self.objects[route.split("/")[-1]]
        if route == "/git/commits":
            with self.lock:
                oid = f"{len(self.objects):040x}"
                self.objects[oid] = dict(body, sha=oid, tree=dict(sha=body["tree"]))
                return dict(sha=oid)
        assert route.startswith("/git/refs")
        key = body["ref"][5:] if method == "POST" else route.removeprefix("/git/refs/")
        if self.barrier and key == m.SLOT:
            self.barrier.wait(3)
        with self.lock:
            if method == "POST":
                if key in self.refs:
                    raise RuntimeError("GitHub POST failed (422)")
            else:
                assert not body["force"] and method == "PATCH"
                if [self.refs[key]] != self.objects[body["sha"]]["parents"]:
                    raise RuntimeError("GitHub PATCH failed (422)")
            self.refs[key] = body["sha"]


def choose(api, agent, history=None, n=1):
    import hashlib
    item = api.items[n]
    text = item["title"] + "\n\n" + item["body"]
    return m.dispatch(api, agent, n, hashlib.sha256(text.encode()).hexdigest(), history=history)


def test_order_claim_recheck_and_complete():
    api = Repo()
    state = choose(api, "zenith")
    assert state["approval"] == "101" and state["multi"]
    assert m.valid(api, state) and m.pending(api) == state
    order = json.loads(m.coord_message.decode(api.comments[0]).removeprefix(m.ORDER))
    assert order == dict(issue=1, agent="zenith", chooseEvidencePeer=True, revision=REV, fence=state["fence"],
                         task=api.items[1]["title"]+"\n\n"+api.items[1]["body"])
    assert "parser" not in api.objects[state["oid"]]["message"]
    assert not any(x["name"] == "8i:ready" for x in api.items[1]["labels"])
    api.items[2] = issue(2)
    assert choose(api, "solaris") == state and len(api.comments) == 1
    q.finish(api, "zenith", 1, state["fence"], "f"*64)
    assert not m.pending(api)
    assert choose(api, "solaris", n=2)["issue"] == 2


@pytest.mark.parametrize("change", [
    lambda a: a.items[1].update(assignees=[{}]),
    lambda a: a.items[1].update(state="closed"),
    lambda a: a.items[1].update(locked=True),
    lambda a: a.items[1].update(body="ghp_"+"Z"*20),
    lambda a: a.items[1].update(labels=[dict(name="agent:working")]),
    lambda a: a.items[1].update(pull_request={}),
    lambda a: a.items[1]["user"].update(type="Bot"),
    lambda a: setattr(a, "prs", 1),
    lambda a: setattr(a, "role", "write"),
    lambda a: a.timeline.append(dict(event="cross-referenced", source=dict(issue=dict(pull_request={})))),
    lambda a: a.timeline.append(dict(event="closed")),
])
def test_denied(change):
    api = Repo()
    change(api)
    assert not choose(api, "zenith") and not api.refs and not api.comments


@pytest.mark.parametrize("change", [
    lambda a: a.items[1].update(labels=[dict(name="8i:ready")]),
    lambda a: a.items[1].update(title="Fix security permissions"),
    lambda a: a.items[1].update(body="明确前置：another task"),
    lambda a: a.items[1].update(body="Fix a GPU deployment"),
    lambda a: a.items[1].update(body="Fix a planning proposal"),
    lambda a: a.items[1].update(body="Fix a password dialog"),
    lambda a: a.items[1].update(body="Already fixed by a newer release"),
])
def test_topics_go_to_agent_unchanged(change):
    api = Repo()
    change(api)
    assert choose(api, "zenith")
    item = api.items[1]
    assert json.loads(m.coord_message.decode(api.comments[0]).removeprefix(m.ORDER))["task"] == item["title"] + "\n\n" + item["body"]


def test_undelivered_dataset_slice():
    api = Repo()
    api.items[1].update(title="Build historical pull request corpus",
                        body="Store immutable identifiers in schemas.\n- [ ] Capture PR IDs")
    api.timeline.append(dict(event="cross-referenced", source=dict(issue=dict(state="closed"))))
    assert choose(api, "solaris")["issue"] == 1


@pytest.mark.parametrize("change", [
    lambda a: a.items[1].update(title="Fix a different report"),
    lambda a: a.items[1].update(body="Completely different bug"),
    lambda a: setattr(a, "rev", "c"*40),
    lambda a: setattr(a, "prs", 1),
    lambda a: a.items[1].update(assignees=[{}]),
    lambda a: setattr(a, "role", "write"),
])
def test_revalidate(change):
    api = Repo()
    state = choose(api, "solaris")
    change(api)
    assert not m.valid(api, state)


def test_failure_timeout_does_not_repeat(monkeypatch):
    api = Repo()
    api.timeout = True
    with pytest.raises(TimeoutError):
        choose(api, "zenith")
    state = m.pending(api)
    monkeypatch.setattr(m.time, "time", lambda: state["expires"]+1501)
    api.items[1]["labels"] = []
    assert not m.pending(api) and not choose(api, "solaris")
    assert len(api.comments) == 1


def test_cas_across_different_issues():
    api = Repo()
    api.barrier = Barrier(2)

    def acquire(i):
        return m.acquire(api, None, dict(issue=i, fence=str(i)*32, revision=REV, expires=300))

    with ThreadPoolExecutor(2) as pool:
        assert sum(pool.map(acquire, [1, 2])) == 1


class TimeoutRepo(Repo):
    def __init__(self):
        super().__init__()
        self.extra = []
        self.earlier = []
        self.files = [dict(filename=".github/workflows/owner-dispatch.yml", status="modified")]
        self.bot = dict(login="github-actions[bot]", id=41898282, type="Bot")
        self.edited = False

    def __call__(self, method, path, body):
        if method == "GET" and "/comments" in path:
            late = dict(id=2000, user=dict(login="maint", id=4, type="User"), created_at="z", updated_at="z")
            return self.earlier + [dict(id=1000+i, user=self.bot, body=b, created_at="original",
                         updated_at="edited" if self.edited else "original")
                    for i, b in enumerate(self.comments)] + [dict(late, **e) for e in self.extra]
        if method == "GET" and "/compare/" in path:
            return dict(status="ahead", files=self.files)
        return super().__call__(method, path, body)


@pytest.fixture
def stalled(monkeypatch):
    from product.github_apps import solver_failover as f
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    monkeypatch.setenv("GITHUB_REPOSITORY", q.REPO)
    monkeypatch.setenv("GITHUB_REF", "refs/heads/main")
    monkeypatch.setenv("GITHUB_REF_PROTECTED", "true")
    monkeypatch.setenv("GITHUB_SHA", REV)
    monkeypatch.setenv("OWNER_PEER", "1")
    monkeypatch.setattr(f.time, "time", lambda: 10000)
    api = TimeoutRepo()
    old = choose(api, "zenith", history=lambda *a: [dict(pr=3)])
    api.timeline = [dict(event="labeled", actor=api.bot, label=dict(name=m.WORKING)),
                    dict(event="commented", actor=api.bot, id=1000, body=api.comments[0])]
    monkeypatch.setenv("GITHUB_EVENT_NAME", "schedule")
    monkeypatch.setattr(f.time, "time", lambda: old["expires"] + 1500)
    return f, api, old


def test_solver_timeout_transfer_once(stalled, monkeypatch):
    from product.github_apps import multi_delivery, peer_revision
    import owner_peer as peer
    f, api, old = stalled
    multi_delivery.coordinate(api)
    saved = m.pending(api)
    assert saved["previous"] == old["oid"] and saved["failover"] == "solver_timeout"
    assert saved["agent"] == "solaris" and saved["fence"] != old["fence"]
    assert saved.get("round", 1) == 1 and "feedback_sha256" not in saved
    assert api.objects[saved["oid"]]["parents"] == [old["oid"]]
    assert m.slot(api)["fence"] == saved["fence"]
    order, solution, verdict = peer.read(q.pages(api, "/issues/1/comments"), saved)
    assert order["agent"] == "solaris" and order["history"] == [dict(pr=3)]
    assert not solution and not verdict
    monkeypatch.setattr(f.time, "time", lambda: saved["expires"] + 1501)
    assert not f.transfer(api) and not peer_revision.revise(api)
    assert len(api.comments) == 2


@pytest.mark.parametrize("change", [
    None, {"actor": {"id": 1}}, {"actor": None}, {"commit_id": "d"*40},
    {"commit_id": None}, {"event": "cross-referenced"}, {"event": "unassigned"},
    "duplicate",
])
def test_post_cas_reference_must_be_this_actions_claim(stalled, monkeypatch, change):
    f, api, old = stalled
    advance = q.advance

    def with_reference(*args):
        state = advance(*args)
        event = dict(event="referenced", actor=api.bot, commit_id=state["oid"])
        if change == "duplicate":
            api.timeline.append(event)
        elif change:
            event.update(change)
        api.timeline.append(event)
        return state

    monkeypatch.setattr(q, "advance", with_reference)
    if change is None:
        saved = f.transfer(api)
        assert saved["agent"] == "solaris" and saved["previous"] == old["oid"]
        assert len(api.comments) == 2
    else:
        with pytest.raises(ValueError):
            f.transfer(api)
        assert len(api.comments) == 1
    before = list(api.comments)
    assert not f.transfer(api) and api.comments == before


def test_preexisting_actions_reference_is_not_a_transfer_receipt(stalled):
    f, api, old = stalled
    api.timeline.append(dict(event="referenced", actor=api.bot, commit_id=old["oid"]))
    assert not f.transfer(api) and q.head(api, 1) == old["oid"]
    assert len(api.comments) == 1


def test_transfer_accepts_dispatch_only_change(stalled, monkeypatch):
    f, api, old = stalled
    api.rev = "e"*40
    monkeypatch.setenv("GITHUB_SHA", api.rev)
    saved = f.transfer(api)
    assert saved["revision"] == api.rev and saved["previous"] == old["oid"]


@pytest.mark.parametrize("change", [
    lambda a: a.extra.append(dict(body="8i-solution-v1\n{}")),
    lambda a: a.extra.append(dict(body="8i-review-v1\n{}")),
    lambda a: a.extra.append(dict(body="please wait")),
    lambda a: a.timeline.append(dict(event="unassigned")),
    lambda a: a.timeline.append(dict(event="comment_deleted")),
    lambda a: a.timeline[0].update(actor=dict(id=1)),
    lambda a: a.comments.clear(),
    lambda a: setattr(a, "edited", True),
    lambda a: setattr(a, "role", "read"),
    lambda a: setattr(a, "prs", 1),
    lambda a: a.items[1].update(locked=True),
    lambda a: a.items[1].update(assignees=[dict(id=12)]),
    lambda a: a.items[1].update(body="Fails with changed task"),
    lambda a: a.items[1].update(id=102),
    lambda a: a.items[1]["labels"].append(dict(name="agent:blocked")),
])
def test_no_transfer_after_intervention(stalled, change):
    f, api, old = stalled
    change(api)
    initial = list(api.comments)
    assert not f.transfer(api)
    assert q.head(api, 1) == old["oid"] and api.comments == initial


def converse(api):
    """The nomination that precedes every claim, after a person's own comment."""
    rows = [dict(id=11, user=dict(login="maint", id=4, type="User"), body="Seen again today",
                 created_at="a", updated_at="a"),
            dict(id=12, user=dict(login="zenith-of-8i[bot]", id=368899384, type="Bot"),
                 body="8i-interest-v1\n{}", created_at="b", updated_at="b")]
    api.earlier = rows
    api.timeline[:0] = [dict(event="commented", actor=r["user"], id=r["id"], body=r["body"]) for r in rows]


def test_transfer_after_nomination_and_earlier_discussion(stalled):
    f, api, old = stalled
    converse(api)
    saved = f.transfer(api)
    assert saved["agent"] == "solaris" and saved["previous"] == old["oid"]
    assert len(api.comments) == 2 and not f.transfer(api)


@pytest.mark.parametrize("change", [
    lambda a: a.earlier[0].update(updated_at="z"),
    lambda a: a.earlier[0].update(updated_at="original"),
    lambda a: a.extra.append(dict(body="please wait")),
    lambda a: a.timeline.append(dict(event="comment_deleted")),
    lambda a: a.timeline.append(dict(event="labeled", actor=dict(id=4), label=dict(name=m.WORKING))),
    lambda a: a.timeline.pop(2),
])
def test_conversation_never_hides_a_later_intervention(stalled, change):
    f, api, old = stalled
    converse(api)
    change(api)
    assert not f.transfer(api)
    assert q.head(api, 1) == old["oid"] and len(api.comments) == 1


@pytest.mark.parametrize("age", [1499, 86400, 100000])
def test_timeout_bounds(stalled, monkeypatch, age):
    f, api, old = stalled
    monkeypatch.setattr(f.time, "time", lambda: old["expires"] + age)
    assert not f.transfer(api) and len(api.comments) == 1


@pytest.mark.parametrize("field", ["consumed", "run", "handoff", "previous", "failover", "feedback_sha256"])
def test_refuse_prior_execution(stalled, field):
    f, api, old = stalled
    q.advance(api, old, dict(old, **{field: "x"}))
    assert not f.transfer(api) and len(api.comments) == 1


@pytest.mark.parametrize("change", [
    dict(filename="internal/cloud/a.go", status="modified"),
    dict(filename=".github/workflows/other.yml", status="modified"),
    dict(filename=".github/workflows/owner-dispatch.yml", status="renamed"),
])
def test_reject_non_dispatch_changes(stalled, monkeypatch, change):
    f, api, old = stalled
    api.files = [change]
    api.rev = "e"*40
    monkeypatch.setenv("GITHUB_SHA", api.rev)
    assert not f.transfer(api) and len(api.comments) == 1


def test_transfer_cas_race(stalled):
    f, api, old = stalled
    api.barrier = Barrier(2)
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(f.transfer, [api, api]))
    assert sum(bool(x) for x in results) == 1 and len(api.comments) == 2


def test_transfer_post_unknown_is_not_repeated(stalled):
    f, api, old = stalled
    api.timeout = True
    with pytest.raises(TimeoutError):
        f.transfer(api)
    assert not f.transfer(api) and len(api.comments) == 2


def test_malformed_order_blocks_only_this_transfer(stalled):
    f, api, old = stalled
    api.comments[0] = m.ORDER + "{"
    api.timeline[1]["body"] = api.comments[0]
    assert not f.transfer(api) and q.head(api, 1) == old["oid"]


def test_late_solution_after_slot_takeover_never_redispatches(stalled, monkeypatch):
    f, api, old = stalled
    acquire = m.acquire
    def late(*args):
        obtained = acquire(*args)
        api.extra.append(dict(body="8i-solution-v1\n{}"))
        return obtained
    monkeypatch.setattr(m, "acquire", late)
    with pytest.raises(ValueError):
        f.transfer(api)
    assert not f.transfer(api) and len(api.comments) == 1


@pytest.mark.parametrize("phrase", [
    "Duplicate submissions incorrectly release an existing job",
    "A duplicate job fails on the second request",
    "The client fails when handling a DUPLICATE REQUEST",
    "A duplicate submission returns an unexpected result",
    "Do not drop the original job during a retry on a duplicate.",
    "Retry on a duplicate incorrectly cancels pending work",
])
def test_duplicate_behavior_is_not_issue_triage(phrase):
    api = Repo()
    item = api.items[1]
    item.update(title=phrase, body="A retry incorrectly removes the original job.")
    original = item["title"] + "\n\n" + item["body"]
    assert m.task_for(item) == original
    saved = choose(api, "zenith")
    assert saved and m.valid(api, saved)
    assert m.task_for(item, working=True) == original
    assert json.loads(m.coord_message.decode(api.comments[0]).removeprefix(m.ORDER))["task"] == original


@pytest.mark.parametrize("body,label", [
    ("Duplicate of #123", ""),
    ("Duplicate #123", ""),
    ("Duplicate issue, see #123.", ""),
    ("Marked as duplicate", ""),
    ("Duplicate submissions fail. Duplicate of #12.", ""),
    ("Retry on a duplicate of #123", ""),
    ("Retry on a duplicate issue", ""),
    ("duplicate\njob", ""),
    ("Duplicate job requires billing changes", ""),
    ("Duplicate submissions fail", "duplicate"),
    ("Retry on a duplicate.", "Status: DUPLICATE"),
    ("Duplicate requests fail", "duplicate job"),
    ("Duplicate job fails", "agent:blocked"),
])
def test_only_explicit_block_stops_dispatch(body, label):
    api = Repo()
    api.items[1].update(title="Incorrect result for duplicate jobs", body=body,
                        labels=[dict(name=label)] if label else [])
    assert bool(m.task_for(api.items[1])) == (label != "agent:blocked")
    assert bool(choose(api, "zenith")) == (label != "agent:blocked")


def test_no_defect_keyword_needed():
    item = issue(1)
    item.update(title="Duplicate job submissions", body="Record a retry on a duplicate.")
    assert m.task_for(item)


@pytest.mark.parametrize("block", [None, "extra", "unknown", "published", "source"])
def test_reconcile_known_unposted_only(stalled, monkeypatch, block):
    f, api, old = stalled
    current = f.transfer(api)
    if block != "published":
        api.comments.pop()
    api.timeline.append(dict(event="referenced", actor=api.bot, commit_id=current["oid"]))
    if block == "extra":
        api.timeline.append(dict(event="unassigned"))
    if block == "source":
        api.files[0]["filename"] = "scripts/main.py"
    if block != "unknown":
        monkeypatch.setattr(f, "UNPOSTED", {(q.SCOPE, 1): current["oid"]})
    api.rev = "c"*40
    monkeypatch.setenv("GITHUB_SHA", api.rev)
    monkeypatch.setattr(f.time, "time", lambda: current["expires"] + 60)
    before = len(api.comments)
    saved = f.resume_unposted(api)
    if block:
        assert not saved and len(api.comments) == before
    else:
        assert saved["resumed_from"] == current["oid"] and saved["previous"] == old["oid"]
        assert saved["fence"] == current["fence"] and saved["revision"] == api.rev
        assert not f.resume_unposted(api) and len(api.comments) == 2


@pytest.mark.parametrize("reference", ["RFC 3339", "rFc\t3339", "`RFC 3339`"])
def test_rfc3339_body_preserves_dispatched_task(reference):
    api = Repo()
    item = api.items[1]
    item.update(body=f"Parser rejects valid {reference} timestamps.")
    original = item["title"] + "\n\n" + item["body"]
    assert m.task_for(item) == original
    saved = choose(api, "zenith")
    assert saved and m.valid(api, saved)
    assert m.task_for(item, working=True) == original
    assert json.loads(m.coord_message.decode(api.comments[0]).removeprefix(m.ORDER))["task"] == original


@pytest.mark.parametrize("title,body,label", [
    ("Fix RFC 3339", "Parse dates.", ""),
    ("Fix dates", "Use RFC 3339.", "RFC 3339"),
    ("Fix dates", "Use RFC 3339.", "RFC"),
    ("Fix dates", "RFC: change the RFC 3339 parser.", ""),
    ("Fix dates", "RFC 3339 proposal", ""),
    ("Fix dates", "RFC 3339 讨论", ""),
    ("Fix dates", "RFC 33390", ""),
    ("Fix dates", "RFC\n3339", ""),
    ("Fix dates", "RFC 3339 and billing", ""),
    ("Date format", "Use RFC 3339.", ""),
])
def test_no_rfc_wording_rules(title, body, label):
    api = Repo()
    api.items[1].update(title=title, body=body, labels=[dict(name=label)] if label else [])
    assert bool(m.task_for(api.items[1])) == (label != "agent:blocked")
    assert bool(choose(api, "zenith")) == (label != "agent:blocked")


@pytest.mark.parametrize("ids,count,body_ok,expected", [
    ([4, 4], 2, True, True), ([5, 4], 2, True, False), ([4], 2, True, False),
    ([4], 1, False, False), ([], 0, True, False), ([None], 1, True, False)])
def test_edited_report(ids, count, body_ok, expected):
    repo = Repo()

    def api(method, path, data):
        response = repo(method, path, data)
        if path == "/graphql":
            item = response["data"]["repository"]["issue"]
            item.update(lastEditedAt="2026-12-28T01:00:00Z")
            if "userContentEdits" in data["query"]:
                item.update(title=repo.items[1]["title"], body=repo.items[1]["body"] if body_ok else "other",
                            userContentEdits=dict(totalCount=count, nodes=[
                                dict(editor=dict(databaseId=i)) for i in ids]))
        return response

    assert bool(m.review(api, 1, False)) is expected


def test_rejected_report_diagnosis(capsys):
    repo = Repo()
    repo.items[1]["locked"] = True
    assert not choose(repo, "zenith")
    assert json.loads(capsys.readouterr().out) == {"issue": 1, "skipped": "state_or_assignment"}


@pytest.mark.parametrize("closed", [True, False])
def test_late_closure_releases_slot_without_reissuing(closed):
    api = Repo()
    first = choose(api, "zenith")
    api.items[2] = issue(2)
    if closed:
        api.items[1]["state"] = "closed"
    else:
        api.prs = 1
    assert m.pending(api) is None
    assert choose(api, "solaris", n=2)["issue"] == 2
    assert q.head(api, 1) == first["oid"]
    api.prs = 0
    api.items[1]["state"] = "open"
    assert m.pending(api)["issue"] == 2
    assert [json.loads(m.coord_message.decode(c).removeprefix(m.ORDER))["issue"] for c in api.comments] == [1, 2]


def test_unrelated_mention_does_not_supersede_active_order():
    api = Repo()
    first = choose(api, "zenith")
    api.timeline.append(dict(event="cross-referenced", source=dict(issue=dict(pull_request={}))))
    assert m.valid(api, first)
    assert choose(api, "solaris") == first and len(api.comments) == 1


@pytest.mark.parametrize("case", ["mention", "active", "closed", "repair", "linked", "incomplete", "foreign", "errors"])
def test_only_incidental_merged_mentions_allow_dispatch(case):
    api = Repo()
    url = "https://github.com/re8ch/example/pull/7"
    source = dict(state="closed", number=7, html_url=url, pull_request=dict(merged_at="2026-01-01"))
    pr = dict(url=url, state="MERGED", headRefName="docs/ops",
              closingIssuesReferences=dict(totalCount=1, nodes=[dict(url=q.valid_issue(2))]))
    if case == "active":
        source["state"] = "open"
    if case == "closed":
        pr["state"] = "CLOSED"
    if case == "repair":
        pr["headRefName"] = "8i/repair-1"
    if case == "linked":
        pr["closingIssuesReferences"]["nodes"][0]["url"] = q.valid_issue(1)
    if case == "incomplete":
        pr["closingIssuesReferences"]["totalCount"] = 2
    if case == "foreign":
        source["html_url"] = "https://github.com/re8ch/another/pull/7"
    api.timeline.append(dict(event="cross-referenced", source=dict(issue=source)))
    def request(method, path, body):
        if path == "/graphql" and "pullRequest(number:" in body["query"]:
            assert body["variables"] == dict(owner="re8ch", repo="example", number=7)
            return dict(errors=[{}]) if case == "errors" else dict(data=dict(repository=dict(pullRequest=pr)))
        return api(method, path, body)
    assert bool(m.review(request, 1, False)) == (case == "mention")


def test_defer_is_not_completion_and_never_requeues_same_request():
    from product.github_apps import multi_delivery as delivery
    api = Repo()
    state = choose(api, "zenith")
    def call(method, path, body):
        if method == "DELETE":
            assert path == q.ROOT + "/issues/1/labels/agent%3Aworking"
            api.items[1]["labels"].clear()
            return
        return api(method, path, body)
    delivery.defer(call, state, dict(plan=["Already addressed in the current source."], changes=[], tokens=123))
    assert api.items[1]["state"] == "open" and not api.items[1]["labels"]
    assert q.status(api, 1)["decision"] == "deferred"
    assert not m.pending(api) and not choose(api, "solaris")
    api.items[2] = issue(2)
    assert choose(api, "solaris", n=2)["issue"] == 2


def test_choice_requires_the_real_app_comment_and_current_task():
    from product.github_apps import multi_delivery as delivery, owner_identity as identity
    import hashlib
    api = Repo()
    api.items[2] = item = issue(2)
    task = hashlib.sha256((item["title"]+"\n\n"+item["body"]).encode()).hexdigest()
    name, uid = identity.account("solaris")
    comment = dict(user=dict(type="Bot", id=uid, login=name), id=14,
                   body="8i-interest-v1\n"+json.dumps(dict(issue=2, task=task, tokens=10)),
                   created_at=1, updated_at=1, issue_url="https://api.github.com"+q.ROOT+"/issues/2")
    event = dict(action="created", issue=item, comment=comment)
    assert not delivery.nomination(lambda *a: dict(comment, updated_at=2), event)
    assert not delivery.nomination(lambda *a: dict(comment, user=dict(comment["user"], id=1)), event)
    chosen = delivery.nomination(lambda *a: comment, event)
    assert chosen == ("solaris", 2, task)
    assert not m.dispatch(api, "solaris", 2, "0"*64)
    assert m.dispatch(api, *chosen)["issue"] == 2
    assert q.head(api, 1) is None


@pytest.mark.parametrize("selection", [0, 2])
def test_discovery_reads_unmentioned_messages_and_does_not_rebill(monkeypatch, tmp_path, selection):
    from product.github_apps import multi_delivery, owner_identity as identity
    import owner_worker as w
    monkeypatch.setattr(w, 'stagger', lambda *args: None)
    monkeypatch.setattr(w, 'covered', lambda *args: set())
    from unittest.mock import Mock
    items = [dict(issue(n), locked=False, comments=1) for n in (1, 2)]
    messages = [dict(body="Consider the second task", user=dict(type="User",login="owner"), id=12)]
    replies = []
    def api(method, route, data):
        if method == "POST":
            replies.append(route)
            name, uid = identity.account("zenith")
            return dict(data, user=dict(type="Bot", login=name, id=uid))
        if "/comments?" in route:
            return messages
        if route.endswith(("/1", "/2")):
            return items[int(route[-1])-1]
        return [] if "matching-refs" in route else items
    api.scope, api.root = q.SCOPE, q.ROOT
    turn = Mock(return_value=dict(issue=selection, reason="Independent assessment", tokens=12))
    monkeypatch.setattr(multi_delivery.peer.model, "_request", turn)
    for _ in range(2):
        w.discover(api, "zenith", Lock(), lambda: None, tmp_path)
    assert turn.call_count == 1
    assert turn.call_args.args[2]["board"][0]["messages"][0]["text"] == messages[0]["body"]
    assert replies == ([q.ROOT + "/issues/2/comments"] if selection else [])
    messages[0]["body"] = "Changed my mind"
    w.discover(api, "zenith", Lock(), lambda: None, tmp_path)
    assert turn.call_count == 2


@pytest.mark.parametrize("name", ["aurora", "eclipse", "zenith", "solaris", "magnetar", "nebula"])
def test_distinct_named_app_workers(name):
    from product.github_apps import owner_identity as identity
    catalog = json.loads(Path('product/github_apps/catalog.json').read_text())['apps']
    login, uid = identity.account(name)
    assert identity.APP_IDS[name] == catalog[name+'-of-8i']['id']
    assert identity.peer_for(name) != name and identity.peer_for(identity.peer_for(name)) == name
    assert identity.worker(dict(login=login, id=uid, type="Bot"), name)
    assert not identity.worker(dict(login=login, id=uid, type="Bot"), identity.peer_for(name))


@pytest.mark.parametrize("helper", ["solaris", "aurora"])
def test_peer_evidence_resumes_only_current_deferred_claim_once(monkeypatch, tmp_path, helper):
    import sys
    from unittest.mock import Mock
    from product.github_apps import multi_delivery as delivery, owner_identity as identity
    import owner_worker as w
    monkeypatch.setattr(w, 'stagger', lambda *args: None)
    monkeypatch.setattr(w, 'covered', lambda *args: set())

    api = TimeoutRepo()
    old = choose(api, "zenith")
    item = api.items[1]
    item.update(locked=False, comments=1)
    api.timeline = [dict(event="commented", body=api.comments[0])]
    replies = []

    def call(method, path, body):
        if method == "DELETE":
            item["labels"].clear()
            return
        if method == "GET" and "matching-refs" in path:
            return [dict(ref="refs/" + k, object=dict(sha=v))
                    for k, v in api.refs.items() if k.startswith("heads/8i-claims/")]
        if method == "POST" and path.endswith("/comments") and w.coord_message.decode(body["body"]).startswith(w.INTEREST):
            replies.append(body["body"])
            return dict(body, user=user("zenith"))
        return api(method, path, body)

    def user(name):
        login, uid = identity.account(name)
        return dict(login=login, id=uid, type="Bot")

    call.scope, call.root = q.SCOPE, q.ROOT
    solution = dict(plan=["Need test case."], changes=[], tokens=8)
    if helper != "solaris":
        solution["evidencePeer"] = helper
    delivery.defer(call, old, solution)
    prior = q.status(call, 1)
    row = dict(user=user(helper), id=400, created_at=1, updated_at=1,
               body="8i-evidence-reply-v1\n" + json.dumps(dict(issue=1, fence=old["fence"], evidence="Null row in test A")))
    if helper != "solaris":
        assert not w.reply_key(prior, [dict(row, user=user("solaris"))])
    assert not w.reply_key(dict(prior, evidencePeer=""), [row])
    key = w.reply_key(prior, [row])
    assert key and w.reply_key(dict(prior, url="https://github.com/other/repo/issues/1"), [row]) != key
    for invalid in (dict(row, updated_at=2), dict(row, user=user("zenith")),
                    dict(row, body=row["body"].replace(old["fence"], "a"*32)),
                    dict(row, body=row["body"].replace("reply", "request"))):
        assert not w.reply_key(prior, [invalid])
    assert not m.dispatch(call, "zenith", 1, old["task_sha256"], key)
    api.extra.append(row)
    assert not m.dispatch(call, "solaris", 1, old["task_sha256"], key)
    assert not m.dispatch(call, "zenith", 1, old["task_sha256"], "0"*64)
    monkeypatch.setitem(sys.modules, "coord_evidence", Mock())
    turn = Mock(return_value=dict(issue=1, reason="New test case", tokens=9))
    monkeypatch.setattr(delivery.peer.model, "_request", turn)
    w.discover(call, "solaris", Lock(), lambda: None, tmp_path)
    w.discover(call, "zenith", Lock(), lambda: None, tmp_path)
    assert turn.call_count == len(replies) == 1
    assert json.loads(w.coord_message.decode(replies[0]).split("\n")[1])["evidence"] == key
    api.barrier = Barrier(2)
    with ThreadPoolExecutor(2) as pool:
        outcomes = list(pool.map(lambda _: m.dispatch(call, "zenith", 1, old["task_sha256"], key), (1, 2)))
    assert sum(bool(x) for x in outcomes) == 1
    assert len(api.comments) == 2
    state = q.status(call, 1)
    assert state["resumed_from"] == prior["oid"] and state["fence"] != old["fence"]
    assert api.objects[state["oid"]]["parents"] == [prior["oid"]]
    api.barrier = None
    delivery.defer(call, state, dict(plan=["Need further test."], changes=[], tokens=10))
    assert not m.dispatch(call, "zenith", 1, old["task_sha256"], key)


def test_discovery_deduplicates_interest_without_cross_repo_collisions(monkeypatch, tmp_path):
    from unittest.mock import Mock
    from product.github_apps import multi_delivery, owner_identity as identity
    import owner_worker as w
    monkeypatch.setattr(w, 'stagger', lambda *args: None)
    monkeypatch.setattr(w, 'covered', lambda *args: set())
    rows, posts = {}, []

    def api(method, route, data):
        if method == "POST":
            login, uid = identity.account(api.agent)
            row = dict(data, user=dict(type="Bot", login=login, id=uid), id=9, created_at=2, updated_at=2)
            rows.setdefault(api.root, []).append(row)
            posts.append(route)
            return row
        if "/comments?" in route:
            return rows.get(api.root, [])
        if route.endswith("/1"):
            return issue(1)
        return [] if "matching-refs" in route else [dict(issue(1), locked=False, comments=1)]

    turn = Mock(return_value=dict(issue=1, reason="Worth pursuing", tokens=9))
    monkeypatch.setattr(multi_delivery.peer.model, "_request", turn)
    for api.scope, api.root in (("id-1", "/repos/re8ch/acme"), ("id-2", "/repos/other/another")):
        for api.agent in ("zenith", "aurora", "solaris", "eclipse"):
            w.discover(api, api.agent, Lock(), lambda: None, tmp_path)
    assert turn.call_count == 2
    assert posts == ["/repos/re8ch/acme/issues/1/comments", "/repos/other/another/issues/1/comments"]


def test_readable_nomination_edited_comment_only_suppresses_duplicates():
    import owner_worker as w
    from product.github_apps import multi_delivery, owner_identity as identity
    login, uid = identity.account("aurora")
    choice = dict(issue=1, task="a"*64, context="previous unrelated claim", tokens=10)
    body = w.coord_message.encode(w.INTEREST, choice)
    assert not body.startswith("8i-") and choice["task"] not in body
    row = dict(user=dict(type="Bot", login=login, id=uid), id=19, body=body, created_at=1, updated_at=2,
               issue_url="https://api.github.com"+q.ROOT+"/issues/1")
    event = dict(action="created", issue=issue(1), comment=row)
    assert w.nominated([row], 1, choice["task"], None)
    assert w.nominated([dict(row, body=w.INTEREST+json.dumps(choice))], 1, choice["task"], None)
    assert not w.nominated([row], 1, choice["task"], "fresh")
    assert not w.nominated([row], 2, choice["task"], None)
    assert not w.nominated([row], 1, "b"*64, None)
    assert not multi_delivery.nomination(lambda *a: row, event)
    row["updated_at"] = 1
    assert multi_delivery.nomination(lambda *a: row, event) == ("aurora", 1, choice["task"])
    assert not w.messages(None, dict(comments=1), [row])


@pytest.mark.parametrize("race", ["covered", "new_pr", "nominated", "free"])
def test_discovery_rechecks_linked_pr_and_late_interest(race, monkeypatch, tmp_path):
    import owner_worker as w
    from unittest.mock import Mock
    from product.github_apps import multi_delivery, owner_identity as identity
    item = dict(issue(1), node_id="I_1", locked=False, comments=0)
    queries, posts, delays = [], [], []
    monkeypatch.setattr(w.time, "sleep", delays.append)
    def bot(name):
        login, uid = identity.account(name)
        return dict(type="Bot", login=login, id=uid)
    def api(method, route, data):
        if route == "/graphql":
            queries.append(data)
            assert data["variables"]["ids"] == ["I_1"]
            linked = race == "covered" or (race == "new_pr" and len(queries) > 1)
            return dict(data=dict(nodes=[dict(id="I_1", number=1, closedByPullRequestsReferences=dict(totalCount=int(linked)))]))
        if method == "POST":
            posts.append(data)
            return dict(data, user=bot("zenith"))
        if "/comments?" in route:
            if race == "nominated":
                task = w.hashlib.sha256((item["title"]+"\n\n"+item["body"]).encode()).hexdigest()
                return [dict(user=bot("solaris"), body=w.INTEREST + json.dumps(dict(issue=1, task=task)))]
            return []
        if route.endswith("/1"):
            return item
        return [] if "matching-refs" in route else [item]
    api.scope, api.root = q.SCOPE, q.ROOT
    select = Mock(return_value=dict(issue=1, reason="空值会丢失已有数据，我先核对解析步骤。", tokens=9))
    monkeypatch.setattr(multi_delivery.peer.model, "_request", select)
    w.discover(api, "zenith", Lock(), lambda: None, tmp_path)
    assert select.call_count == len(delays) == int(race != "covered")
    assert len(posts) == int(race == "free")
    assert len(queries) == (1 if race == "covered" else 2)
    if posts:
        assert "空值会丢失已有数据" in posts[0]["body"]
        payload = json.loads(w.coord_message.decode(posts[0]["body"]).split("\n")[1])
        assert set(payload) == {"issue", "task", "snapshot", "tokens"}
    delays.clear()
    for name in identity.WORKERS:
        w.stagger(name, api.root, 1)
    assert len(set(delays)) == len(identity.WORKERS)


class BacklogRepo(Repo):
    def __init__(self):
        super().__init__()
        self.rows = {}
        self.current = {}

    def suggest(self, n, agent, cid, **fields):
        import hashlib
        from product.github_apps import owner_identity
        item = self.items.setdefault(n, issue(n))
        item["comments"] = item.get("comments", 0) + 1
        task = hashlib.sha256(m.task_for(item).encode()).hexdigest()
        name, uid = owner_identity.account(agent)
        body = m.coord_message.encode("8i-interest-v1\n", dict(issue=n, task=task, tokens=4) | fields)
        row = dict(user=dict(type="Bot", id=uid, login=name), id=cid, body=body,
                   created_at=cid, updated_at=cid, issue_url="https://api.github.com"+q.ROOT+f"/issues/{n}")
        self.rows.setdefault(n, []).append(row)
        self.current[cid] = row.copy()

    def __call__(self, method, path, body):
        if method == "GET" and path.startswith(q.ROOT + "/issues/comments/"):
            row = self.current.get(int(path.split("/")[-1]))
            if not row:
                raise RuntimeError("GitHub GET failed (404)")
            return row
        if method == "GET" and path.split("?")[0].endswith("/comments"):
            return self.rows[int(path.split("/")[-2])]
        return super().__call__(method, path, body)


@pytest.fixture
def backlog(monkeypatch):
    from product.github_apps import owner_history
    monkeypatch.setattr(owner_history, "examples", lambda api, task: [])
    return BacklogRepo()


def test_recover_missing_event_by_nomination_age_not_issue_position(backlog):
    from product.github_apps import multi_delivery as d
    backlog.suggest(1, "solaris", 22)
    backlog.suggest(3, "pulsar", 11)
    state = d.recover_nominations(backlog)
    assert state["issue"] == 3 and state["agent"] == "pulsar"
    assert q.head(backlog, 1) is None
    q.finish(backlog, "pulsar", 3, state["fence"], "a"*64)
    backlog.items[3]["labels"].clear()
    state = d.recover_nominations(backlog)
    assert state["issue"] == 1 and len(backlog.comments) == 2
    assert d.recover_nominations(backlog) is None


@pytest.mark.parametrize("reason", ["edited", "forged", "missing", "changed", "closed_by_pr", "wrong_evidence"])
def test_stale_nomination_never_blocks_valid_choice(backlog, reason):
    from product.github_apps import multi_delivery as d
    backlog.suggest(1, "aurora", 12, **({"evidence": "f"*64} if reason == "wrong_evidence" else {}))
    backlog.suggest(2, "quasar", 23)
    if reason == "edited":
        backlog.current[12]["updated_at"] += 1
    elif reason == "forged":
        backlog.current[12]["user"] = dict(backlog.current[12]["user"], id=123)
    elif reason == "missing":
        del backlog.current[12]
    elif reason == "changed":
        backlog.items[1]["body"] += " now resolved"
    elif reason == "closed_by_pr":
        backlog.prs = 1
    state = d.recover_nominations(backlog)
    assert state["issue"] == 2 and state["agent"] == "quasar"
    assert q.head(backlog, 1) is None


def test_recovery_never_replays_defer_without_fresh_peer_evidence(backlog):
    from product.github_apps import multi_delivery as d, owner_identity as identity
    from owner_worker import reply_key
    backlog.suggest(1, "eclipse", 10)
    state = d.recover_nominations(backlog)
    def call(method, path, body):
        if method == "DELETE":
            backlog.items[1]["labels"].clear()
            return
        return backlog(method, path, body)
    d.defer(call, state, dict(plan=["Wait for source evidence."], changes=[], tokens=3))
    assert d.recover_nominations(backlog) is None
    old = q.status(backlog, 1)
    login, uid = identity.account("aurora")
    record = dict(issue=1, fence=old["fence"], evidence="New example.")
    backlog.rows[1].append(dict(user=dict(type="Bot", id=uid, login=login), id=11,
        body=m.coord_message.encode("8i-evidence-reply-v1\n", record), created_at=11, updated_at=11))
    key = reply_key(old, backlog.rows[1])
    assert key and d.recover_nominations(backlog) is None
    backlog.suggest(1, "eclipse", 12, evidence=key)
    new = d.recover_nominations(backlog)
    assert new["resumed_from"] == old["oid"] and new["evidence_sha256"] == key
    assert new["fence"] != old["fence"] and len(backlog.comments) == 2


@pytest.mark.parametrize('name', ['master', 'ops/bootstrap'])
def test_claim_requires_repository_default(monkeypatch, name):
    api = Repo()
    monkeypatch.setattr(q, 'DEFAULT_BRANCH', name)
    assert choose(api, 'zenith') is None
    assert not api.comments and not api.refs
    api.default_branch = name
    state = choose(api, 'zenith')
    assert m.valid(api, state)
    api.default_branch = 'main'
    assert not m.valid(api, state)


@pytest.mark.parametrize('name', ['', 'heads/../main', 'heads//main', 'a?ref=b', 'a b', '/main', 'master.lock'])
def test_branch_values_do_not_change_rest_path(name):
    from product.github_apps.owner_links import branch_param
    with pytest.raises(ValueError):
        branch_param(name)


def test_new_main_reissues_only_unanswered_order_to_same_solver(stalled, monkeypatch):
    import owner_peer as peer
    f, api, old = stalled
    api.extra.append(dict(id=80, user=dict(type="User", login="owner"), body="Look at the new example"))
    api.rev = "d" * 40
    monkeypatch.setenv("GITHUB_SHA", api.rev)
    state = f.refresh_base(api)
    assert state["agent"] == old["agent"] and state["fence"] != old["fence"]
    assert state["refreshed_from"] == old["oid"] and state["revision"] == api.rev
    assert m.pending(api) == state and m.valid(api, state)
    order, solution, verdict = peer.read(q.pages(api, "/issues/1/comments"), state)
    assert order["history"] == [dict(pr=3)] and order["revision"] == api.rev
    assert solution is None and verdict is None
    assert not f.refresh_base(api) and len(api.comments) == 2


@pytest.mark.parametrize("change", ["old_event", "edited_task", "result", "covered", "unprotected"])
def test_new_main_respects_existing_results_and_ownership(stalled, monkeypatch, change):
    f, api, old = stalled
    api.rev = "d" * 40
    monkeypatch.setenv("GITHUB_SHA", api.rev)
    if change == "old_event":
        monkeypatch.setenv("GITHUB_SHA", "b" * 40)
    elif change == "edited_task":
        api.items[1]["body"] += "second task"
    elif change == "result":
        from product.github_apps import owner_identity as identity
        login, uid = identity.account(old["agent"])
        result = dict(issue=1, agent=old["agent"], fence=old["fence"], solution=dict(changes=[]))
        api.extra.append(dict(id=81, user=dict(type="Bot", login=login, id=uid), created_at=2, updated_at=2,
                              body="8i-solution-v1\n" + json.dumps(result)))
    elif change == "covered":
        api.prs = 1
    else:
        monkeypatch.setenv("GITHUB_REF_PROTECTED", "false")
    assert not f.refresh_base(api)
    assert q.status(api, 1) == old and len(api.comments) == 1


def test_opted_out_solver_reconsiders_new_author_evidence_once(backlog):
    from product.github_apps import multi_delivery as d, owner_identity as identity
    from owner_worker import reply_key
    backlog.suggest(1, "eclipse", 10)
    state = d.recover_nominations(backlog)

    def call(method, path, body):
        if method == "DELETE":
            backlog.items[1]["labels"].clear()
            return
        return backlog(method, path, body)

    solution = dict(plan=["Missing receipt."], changes=[], tokens=3, evidencePeer="")
    d.defer(call, state, solution)
    old = q.status(backlog, 1)
    issue = backlog.items[1]
    name, uid = identity.account("eclipse")
    record = dict(issue=1, fence=old["fence"], agent="eclipse", solution=solution)
    response = dict(id=11, user=dict(type="Bot", login=name, id=uid),
                    html_url=old["url"] + "#issuecomment-11", created_at=11, updated_at=11,
                    body=m.coord_message.encode("8i-solution-v1\n", record))
    receipt = dict(id=12, user=issue["user"], author_association="MEMBER",
                   html_url=old["url"] + "#issuecomment-12", created_at=12, updated_at=12,
                   body="Public consumer returned HTTP 404.")
    for invalid in (dict(receipt, updated_at=13), dict(receipt, created_at=9, updated_at=9),
                    dict(receipt, author_association="NONE"), dict(receipt, user=dict(issue["user"], id=123)),
                    dict(receipt, body="Bearer abcdefghijklmnop"), dict(receipt, html_url="other")):
        assert not reply_key(old, [response, invalid], issue)
    for invalid in (dict(response, updated_at=13), dict(response, user=issue["user"])):
        assert not reply_key(old, [invalid, receipt], issue)
    rows = backlog.rows[1]
    rows.extend([response, receipt])
    assert not reply_key(dict(old, fence="a"*32), rows, issue)
    assert not reply_key(dict(old, consumed="b"*64), rows, issue)
    assert not reply_key(dict(old, evidencePeer="solaris"), rows, issue)
    key = reply_key(old, rows, issue)
    assert key and d.recover_nominations(backlog) is None
    backlog.suggest(1, "quasar", 13, evidence=key)
    assert d.recover_nominations(backlog) is None
    backlog.suggest(1, "eclipse", 14, evidence=key)
    new = d.recover_nominations(backlog)
    assert new["resumed_from"] == old["oid"] and new["evidence_sha256"] == key
    assert new["fence"] != old["fence"]
    d.defer(call, new, solution)
    assert d.recover_nominations(backlog) is None
