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
            return dict(data=dict(repository=dict(defaultBranchRef=dict(
                name="main", target=dict(oid=self.rev)), issue=dict(
                    state="OPEN", url=q.valid_issue(n), lastEditedAt=None,
                    assignees=dict(totalCount=0), closedByPullRequestsReferences=dict(totalCount=self.prs)))))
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


def test_order_claim_recheck_and_complete():
    api = Repo()
    state = m.dispatch(api, "zenith")
    assert state["approval"] == "101" and state["multi"]
    assert m.valid(api, state) and m.pending(api) == state
    order = json.loads(api.comments[0].removeprefix(m.ORDER))
    assert order == dict(issue=1, agent="zenith", revision=REV, fence=state["fence"],
                         task=api.items[1]["title"]+"\n\n"+api.items[1]["body"])
    assert "parser" not in api.objects[state["oid"]]["message"]
    assert not any(x["name"] == "8i:ready" for x in api.items[1]["labels"])
    api.items[2] = issue(2)
    assert m.dispatch(api, "solaris") == state and len(api.comments) == 1
    q.finish(api, "zenith", 1, state["fence"], "f"*64)
    assert not m.pending(api)
    assert m.dispatch(api, "solaris")["issue"] == 2


@pytest.mark.parametrize("change", [
    lambda a: a.items[1].update(assignees=[{}]),
    lambda a: a.items[1].update(state="closed"),
    lambda a: a.items[1].update(locked=True),
    lambda a: a.items[1].update(title="Fix security permissions"),
    lambda a: a.items[1].update(body="明确前置：another task"),
    lambda a: a.items[1].update(body="Fix a GPU deployment"),
    lambda a: a.items[1].update(body="Fix a planning proposal"),
    lambda a: a.items[1].update(body="Fix a password dialog"),
    lambda a: a.items[1].update(body="Already fixed by a newer release"),
    lambda a: a.items[1].update(body="ghp_"+"Z"*20),
    lambda a: a.items[1].update(labels=[dict(name="agent:working")]),
    lambda a: a.items[1].update(labels=[dict(name="8i:ready")]),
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
    assert not m.dispatch(api, "zenith") and not api.refs and not api.comments


def test_undelivered_dataset_slice():
    api = Repo()
    api.items[1].update(title="Build historical pull request corpus",
                        body="Store immutable identifiers in schemas.\n- [ ] Capture PR IDs")
    api.timeline.append(dict(event="cross-referenced", source=dict(issue=dict(state="closed"))))
    assert m.dispatch(api, "solaris")["issue"] == 1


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
    state = m.dispatch(api, "solaris")
    change(api)
    assert not m.valid(api, state)


def test_failure_timeout_does_not_repeat(monkeypatch):
    api = Repo()
    api.timeout = True
    with pytest.raises(TimeoutError):
        m.dispatch(api, "zenith")
    state = m.pending(api)
    monkeypatch.setattr(m.time, "time", lambda: state["expires"]+1501)
    api.items[1]["labels"] = []
    assert not m.pending(api) and not m.dispatch(api, "solaris")
    assert len(api.comments) == 1


def test_cas_across_different_issues():
    api = Repo()
    api.barrier = Barrier(2)

    def acquire(i):
        return m.acquire(api, None, dict(issue=i, fence=str(i)*32, revision=REV, expires=300))

    with ThreadPoolExecutor(2) as pool:
        assert sum(pool.map(acquire, [1, 2])) == 1
