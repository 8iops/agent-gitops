import json
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier, Lock

import pytest
from product.github_apps import owner_queue as q


class Repo:
    def __init__(self):
        self.tip = None
        self.branch = dict(name="main", target=dict(oid="a"*40))
        self.issue = dict(url=q.valid_issue(1), state="OPEN", lastEditedAt=None,
                          labels=dict(totalCount=2, nodes=[dict(name=q.READY), dict(name="project:runtime")]),
                          assignees=dict(totalCount=0), closedByPullRequestsReferences=dict(totalCount=0))
        self.event = dict(event="labeled", label=dict(name=q.READY), id=123,
                          created_at="2026-03-01T00:00:00Z", actor=dict(type="User", login="maint", id=8))
        self.permission = dict(role_name="maintain", user=dict(id=8))
        self.objects = {"a"*40: dict(tree=dict(sha="b"*40))}
        self.lock = Lock()
        self.barrier = None
        self.timeout = False

    def __call__(self, method, path, data):
        if path == "/graphql":
            assert data["variables"]["number"] == 1
            return dict(data=dict(repository=dict(defaultBranchRef=self.branch, issue=self.issue)))
        assert path.startswith(q.ROOT)
        path = path[len(q.ROOT):].split("?")[0]
        if path == "/issues":
            return [dict(number=4, pull_request={}), dict(number=1)]
        if path == "/issues/1/events":
            return [self.event]
        if path == "/collaborators/maint/permission":
            return self.permission
        if path == "/git/ref/" + q.ref(1):
            if not self.tip:
                raise RuntimeError("GitHub GET failed (404)")
            return dict(ref="refs/"+q.ref(1), object=dict(type="commit", sha=self.tip))
        if path.startswith("/git/commits/"):
            return self.objects[path.split("/")[-1]]
        if path == "/git/commits":
            with self.lock:
                sha = f"{len(self.objects):040x}"
                assert data["tree"] == "b"*40
                self.objects[sha] = dict(data, sha=sha, tree=dict(sha=data["tree"]))
                return dict(sha=sha)
        if self.barrier:
            self.barrier.wait(3)
        with self.lock:
            if method == "POST":
                assert path == "/git/refs" and data["ref"] == "refs/"+q.ref(1)
                if self.tip:
                    raise RuntimeError("GitHub POST failed (422)")
            else:
                assert method == "PATCH" and path == "/git/refs/"+q.ref(1) and data["force"] is False
                if self.objects[data["sha"]]["parents"] != [self.tip]:
                    raise RuntimeError("GitHub PATCH failed (422)")
            self.tip = data["sha"]
            if self.timeout:
                raise TimeoutError()


def race(api, fn, key):
    api.barrier = Barrier(2)
    with ThreadPoolExecutor(2) as pool:
        results = list(pool.map(fn, q.AGENTS))
    api.barrier = None
    winners = [x for x in results if x[key]]
    assert len(winners) == 1
    return winners[0]


def test_race_replay_and_new_approval():
    api = Repo()
    winner = race(api, lambda agent: q.claim(api, agent), "claimed")
    args = (api, winner["agent"], 1, winner["fence"])
    race(api, lambda _: q.reserve(*args), "reserved")
    assert not q.reserve(*args)["reserved"]
    assert q.finish(*args, "run-1")["finished"]
    assert q.finish(*args, "run-1")["replay"]
    with pytest.raises(ValueError):
        q.finish(*args, "run-2")
    assert not q.claim(api, "zenith")["claimed"]
    api.event["id"] += 1
    assert q.claim(api, "solaris")["claimed"]


def test_fence_and_unknown_delivery(monkeypatch):
    api = Repo()
    monkeypatch.setattr(q.time, "time", lambda: 100)
    lease = q.claim(api, "zenith")
    monkeypatch.setattr(q.time, "time", lambda: 401)
    new = race(api, lambda agent: q.claim(api, agent), "claimed")
    assert not q.reserve(api, "zenith", 1, lease["fence"])["reserved"]
    api.timeout = True
    with pytest.raises(TimeoutError):
        q.reserve(api, new["agent"], 1, new["fence"])
    monkeypatch.setattr(q.time, "time", lambda: 10000)
    assert not q.reserve(api, new["agent"], 1, new["fence"])["reserved"]
    assert not q.claim(api, "solaris")["claimed"]
    assert q.status(api, 1)["state"] == "unconfirmed"


@pytest.mark.parametrize("change", [
    lambda a: a.issue.update(state="CLOSED"),
    lambda a: a.issue.update(lastEditedAt=a.event["created_at"]),
    lambda a: a.issue["assignees"].update(totalCount=1),
    lambda a: a.issue["closedByPullRequestsReferences"].update(totalCount=1),
    lambda a: a.issue["labels"]["nodes"][1].update(name="project:other"),
    lambda a: a.issue["labels"].update(totalCount=3),
    lambda a: a.issue["labels"]["nodes"][0].update(name="agent:working"),
    lambda a: a.branch["target"].update(oid="f"*40),
    lambda a: a.permission.update(role_name="write"),
    lambda a: a.event.update(id=999),
    lambda a: a.event.update(event="unlabeled"),
    lambda a: a.event["actor"].update(type="Bot"),
])
def test_recheck(change):
    api = Repo()
    lease = q.claim(api, "zenith")
    change(api)
    assert not q.reserve(api, "zenith", 1, lease["fence"])["reserved"]


def test_cli(monkeypatch, capsys):
    api = Repo()
    monkeypatch.setattr(q, "github_api", lambda _: api)
    monkeypatch.setenv("GH_TOKEN", "test")
    monkeypatch.setenv("GITHUB_REF", "refs/heads/untrusted")
    monkeypatch.setattr("sys.argv", ["q", "claim", "zenith"])
    with pytest.raises(ValueError):
        q.main()
    monkeypatch.setattr("sys.argv", ["q", "status", "1"])
    q.main()
    assert json.loads(capsys.readouterr().out) is None


class Bridge(Repo):
    def __init__(self):
        super().__init__()
        self.author = "Woomou"
        self.body = dict(path="runtime/agent-town/bridge.py", first=1, last=2, description="fix")
        self.comments = []

    def __call__(self, method, path, data):
        route = path.split("?")[0][len(q.ROOT):]
        if route == "/git/matching-refs/heads/8i-claims/":
            return [dict(ref="refs/"+q.ref(1))] if self.tip else []
        if route == "/issues/1":
            return dict(labels=self.issue["labels"]["nodes"], state="open", html_url=self.issue["url"],
                        user=dict(login=self.author, type="User"), assignees=[], body=json.dumps(self.body))
        if route == "/issues/1/labels":
            assert method == "POST" and data == {"labels": ["agent:working"]}
            self.issue["labels"]["nodes"].append(dict(name="agent:working"))
            self.issue["labels"]["totalCount"] += 1
            return
        if route == "/issues/1/comments":
            if method == "GET":
                return self.comments
            self.comments.append(dict(user=dict(login="github-actions[bot]", type="Bot"),
                                      body=data["body"], created_at="t", updated_at="t"))
            return self.comments[-1]
        return super().__call__(method, path, data)


def test_dispatch_wait_collect(tmp_path, monkeypatch):
    from product.github_apps import owner_dispatch as d
    monkeypatch.chdir(tmp_path)
    api = Bridge()
    assert d.dispatch(api, "zenith")["sent"]
    assert d.dispatch(api, "zenith")["waiting"]
    assert not d.dispatch(api, "solaris")["sent"]
    assert len(api.comments) == 1
    order = json.loads(api.comments[0]["body"].removeprefix(d.ORDER))
    reply = dict(issue=1, agent="zenith", fence=order["fence"], edit=dict(agent="centurion-zenith"))

    def respond(login, obj):
        api.comments.append(dict(user=dict(login=login, id=368899384, type="Bot"), body=d.RESULT+json.dumps(obj),
                                 created_at="t", updated_at="t"))

    respond("fake[bot]", reply)
    respond("zenith-of-8i[bot]", dict(reply, fence="stale"))
    respond("zenith-of-8i[bot]", dict(reply, edit=dict(agent="centurion-solaris")))
    assert d.dispatch(api, "zenith")["waiting"]
    assert not d.OUTPUT.exists()
    respond("zenith-of-8i[bot]", reply)
    assert d.dispatch(api, "zenith")["received"]
    assert json.loads(d.OUTPUT.read_text()) == dict(order=order, edit=reply["edit"])
    q.finish(api, "zenith", 1, order["fence"], "pr-20")
    d.OUTPUT.unlink()
    assert not d.dispatch(api, "zenith")["sent"]


@pytest.mark.parametrize("change", [
    lambda a: setattr(a, "author", "other"),
    lambda a: a.issue.update(lastEditedAt="2025-01-01T00:00:00Z"),
    lambda a: a.body.update(path="../bridge.py"),
    lambda a: a.body.update(first=True),
    lambda a: a.body.update(first=3),
    lambda a: a.body.update(untrusted=True),
    lambda a: a.issue["labels"]["nodes"][1].update(name="project:governance"),
])
def test_dispatch_denied(tmp_path, monkeypatch, change):
    from product.github_apps import owner_dispatch as d
    monkeypatch.chdir(tmp_path)
    api = Bridge()
    change(api)
    assert not d.dispatch(api, "zenith")["sent"]
    assert not api.tip and not api.comments


def test_single_consumption_even_on_failed_validation(monkeypatch, tmp_path):
    from product.github_apps import owner_dispatch as d
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("GITHUB_RUN_ID", "772")
    api = Bridge()
    assert d.dispatch(api, "zenith")["sent"]
    state = q.status(api, 1)
    result = dict(edit={"private": "should not appear"}, order={})
    race(api, lambda _: {"consumed": d.consume(api, state, result)}, "consumed")
    current = q.status(api, 1)
    assert current["run"] == "772" and len(current["consumed"]) == 64
    assert "private" not in api.objects[current["oid"]]["message"]
    assert not d.consume(api, current, result)
    assert not d.pending(api, "zenith")
    assert not d.dispatch(api, "zenith")["sent"]
    assert not d.OUTPUT.exists()


def test_stale_fences_do_not_block_other_work(monkeypatch, tmp_path):
    from product.github_apps import owner_dispatch as d
    monkeypatch.chdir(tmp_path)
    api = Bridge()
    assert d.dispatch(api, "zenith")["sent"]
    state = q.status(api, 1)
    monkeypatch.setattr(q.time, "time", lambda: state["expires"] + 1500)
    assert not d.pending(api, "zenith")
    assert not d.consume(api, state, {})
    assert not q.claim(api, "solaris", 1)["claimed"]
