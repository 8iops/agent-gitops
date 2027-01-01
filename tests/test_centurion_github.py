import pytest
from product.github_apps import centurion as broker


def test_broker(monkeypatch):
    install = dict(id=7, app_id=6194883, suspended_at=None, account=dict(type="Organization", id=3, login="org"),
                   permissions={"contents": "read", "issues": "write", "administration": "write"})
    requests = []
    def auth(method, path, body):
        if method == "GET":
            return [install]
        requests.append(body)
        return {"token": "test-only"}

    def token_api(method, path, body):
        if method == "GET":
            return {"repositories": [dict(full_name="org/repo", owner={"id": 3}, id=123)]}
        assert (method, path) == ("DELETE", "/installation/token")

    monkeypatch.setattr(broker, "github_api", lambda token: token_api)
    assert broker.resolve(auth, set(), "") == []
    with pytest.raises(RuntimeError, match="incomplete"):
        broker.resolve(auth, {4}, "")
    with pytest.raises(RuntimeError, match="incomplete"):
        broker.resolve(auth, {3, 4}, "")
    assert not requests
    assert broker.resolve(auth, {3}, "")[0]["repository"] == "org/repo"
    assert requests == [{"permissions": {"metadata": "read"}}]
    with pytest.raises(ValueError):
        broker.resolve(auth, {3}, "org/repo", True)
    broker.resolve(auth, {3}, "org/repo")
    assert requests[-1] == {"repository_ids": [123], "permissions": {"contents": "read", "issues": "read"}}
    with pytest.raises(PermissionError):
        broker.resolve(auth, {3}, "org/other")
    install["suspended_at"] = "now"
    before = list(requests)
    with pytest.raises(RuntimeError, match="incomplete"):
        broker.resolve(auth, {3}, "")
    with pytest.raises(PermissionError):
        broker.resolve(auth, {3}, "org/repo")
    assert requests == before


def test_write_token_is_refused_while_a_work_order_runs(monkeypatch):
    import http.client
    import json
    servers, granted = [], []

    class Server(broker.ThreadingHTTPServer):
        def __init__(self, address, handler):
            super().__init__(("127.0.0.1", 0), handler)
            servers.append(self)

    monkeypatch.setenv("GITHUB_APP_SIGNING_PEM", "test-only")
    monkeypatch.setenv("GITHUB_APP_ORG_IDS", "3")
    monkeypatch.setenv("GITHUB_AGENT_SIGNING_PEM", "agent-fixture")
    monkeypatch.setenv("AGENT_TOWN_AGENT_REF", "centurion-zenith")
    monkeypatch.setattr(broker, "ThreadingHTTPServer", Server)
    monkeypatch.setattr(broker, "assertion", lambda *_: "test-only")
    monkeypatch.setattr(broker, "github_api", lambda token: None)
    monkeypatch.setattr(broker, "resolve", lambda auth, orgs, target, write, slug: granted.append(slug) or [])
    working = [True]
    broker.start(lambda: not working[0])

    def ask(write, target="org/repo", **extra):
        client = http.client.HTTPConnection(*servers[0].server_address, timeout=5)
        client.request("POST", "/", json.dumps(dict(repository=target, write=write, **extra)),
                       {"Host": "127.0.0.1:8768", "X-Centurion": "github"})
        return client.getresponse().status

    try:
        assert (ask(True), ask(False), granted) == (403, 200, ["8i-agent"])
        working[0] = False
        assert ask(True, actor="solaris-of-8i") == 403
        assert (ask(True), granted) == (200, ["8i-agent", "zenith-of-8i"])
        assert ask(True, "re8ch/id-1367237854") == 200
        assert granted[-1] == "zenith-of-8i"
    finally:
        servers[0].shutdown()
        servers[0].server_close()


def test_signer_is_only_in_tool_container():
    from pathlib import Path
    import yaml

    path = Path(__file__).resolve().parents[1] / "releases/agent-runtime-exact-centurion/resources.yaml"
    for item in yaml.safe_load_all(path.read_text()):
        pod = item["spec"]["template"]["spec"]
        for container in pod["containers"]:
            names = [e for e in container.get("env", []) if e["name"].startswith("GITHUB_APP_")]
            if container["name"] != "userhub-tools":
                assert not names
                continue
            assert len(names) == 2
            for entry in names:
                binding = entry["valueFrom"]["secretKeyRef"]
                assert binding["name"] == item["metadata"]["name"] + "-login"
                assert binding["key"] == entry["name"]


@pytest.mark.parametrize("failure", [None, "page", "owner", "revoke", "truncated", "duplicate"])
def test_list_bounded_parallel_discovery(monkeypatch, failure):
    import threading

    lock = threading.Lock()
    barrier = threading.Barrier(3, timeout=5)
    active, minted, revoked = set(), [], []
    installs = [
        dict(id=i, app_id=6194883, suspended_at=None,
             account=dict(type="Organization", id=i, login=f"org{i}"),
             permissions={"issues": "write"}) for i in (4, 2, 3, 1, 5)
    ]

    def auth(method, path, body):
        if method == "GET":
            return installs
        assert method == "POST" and body == {"permissions": {"metadata": "read"}}
        token = int(path.split("/")[3])
        with lock:
            minted.append(token)
            active.add(token)
            assert len(active) <= 3
        return {"token": token}

    def github_api(token):
        def call(method, path, body):
            if method == "DELETE":
                assert path == "/installation/token"
                with lock:
                    active.remove(token)
                    revoked.append(token)
                if failure == "revoke" and token == 4:
                    raise RuntimeError("revoke")
                return
            assert method == "GET" and body is None
            page = int(path.split("page=")[-1])
            if page == 1 and token in (4, 2, 3):
                barrier.wait()
            if token == 4 and page == 2 and failure == "page":
                raise RuntimeError("page")
            owner = 99 if failure == "owner" and token == 4 else token
            count = 100 if token == 4 and page == 1 else 1
            if failure == "truncated" and token == 4 and page == 2:
                count = 0
            if failure == "duplicate" and token == 4 and page == 2:
                page = 1
            return {"total_count": 101 if token == 4 else 1, "repositories": [
                {"full_name": f"org{token}/r{page}-{n}", "owner": {"id": owner}}
                for n in reversed(range(count))
            ]}
        return call

    monkeypatch.setattr(broker, "github_api", github_api)
    if failure:
        with pytest.raises(ValueError if failure == "owner" else RuntimeError):
            broker.resolve(auth, set(range(1, 6)), "")
    else:
        result = broker.resolve(auth, set(range(1, 6)), "")
        assert len(result) == 105
        assert all(item["permissions"] == {"issues": "write"} for item in result)
        names = [item["repository"] for item in result]
        assert names == sorted(names)
        assert "org4/r2-0" in names
        assert sorted(minted) == [1, 2, 3, 4, 5]
    assert not active and sorted(minted) == sorted(revoked)


@pytest.mark.parametrize("args,timeout", [(["list"], 240), (["org/repo", "gh", "issue"], 90)])
def test_github_client_deadlines(monkeypatch, args, timeout):
    import http.client
    import runpy
    import sys
    from pathlib import Path
    from unittest.mock import Mock

    connection = Mock(side_effect=TimeoutError)
    monkeypatch.setattr(http.client, "HTTPConnection", connection)
    monkeypatch.setattr(sys, "argv", ["8i-github", *args])
    with pytest.raises(SystemExit, match="unavailable"):
        runpy.run_path(str(Path(__file__).resolve().parents[1] / "runtime/agent-town/8i-github"))
    connection.assert_called_once_with("127.0.0.1", 8768, timeout=timeout)


@pytest.mark.parametrize("agent", "aurora eclipse magnetar nebula pulsar quasar redshift solaris supernova zenith".split())
def test_individual_writer(monkeypatch, agent):
    slug = broker.writer_slug("centurion-" + agent)
    assert slug == agent + "-of-8i"
    install = dict(id=12, app_id=broker.CATALOG["apps"][slug]["id"], suspended_at=None,
                   account=dict(type="Organization", id=10, login="re8ch"),
                   permissions={key: "write" for key in ["contents", "issues", "administration", "actions", "pull_requests", "discussions"]})
    posts = []
    def auth(method, path, payload):
        if method == "GET":
            return [dict(install, app_id=6194883, id=8), install]
        assert path == "/app/installations/12/access_tokens"
        posts.append(payload)
        return dict(token="fake")
    def client(method, path, payload):
        if method == "GET":
            return dict(repositories=[dict(full_name="re8ch/project", owner=dict(id=10), id=17)])
        assert (method, path) == ("DELETE", "/installation/token")
    monkeypatch.setattr(broker, "github_api", lambda _: client)
    result = broker.resolve(auth, {10}, "re8ch/id-17", True, slug=slug)
    assert result == dict(actor=slug + "[bot]", token="fake", repository="re8ch/project")
    assert posts[-1] == dict(repository_ids=[17], permissions=dict(
        contents="read", issues="write", actions="read", pull_requests="read", discussions="write"))
    install["permissions"]["issues"] = "read"
    with pytest.raises(ValueError):
        broker.resolve(auth, {10}, "re8ch/id-17", True, slug=slug)
    install["suspended_at"] = "revoked"
    with pytest.raises(PermissionError):
        broker.resolve(auth, {10}, "re8ch/id-17", True, slug=slug)


def test_projection_verifies_signer_before_use(monkeypatch):
    import sys
    from pathlib import Path
    import yaml

    root = Path(__file__).resolve().parents[1]
    monkeypatch.syspath_prepend(str(root / "operations/releases"))
    import project_centurion as projection
    item = next(yaml.safe_load_all((root / "releases/agent-runtime-exact-centurion/resources.yaml").read_text()))
    agent = item["metadata"]["name"].removeprefix("centurion-")
    pod = item["spec"]["template"]["spec"]
    container, = [c for c in pod["containers"] if c["name"] == "userhub-tools"]
    field = "GITHUB_AGENT_SIGNING_PEM"
    container["env"] = [e for e in container["env"] if e["name"] != field]
    assert projection.agent_signer(item, {}, agent) is None
    binding = {"key":field,"name": "centurion-" + agent + "-login"}
    container["env"].append(dict(name=field, valueFrom=dict(secretKeyRef=binding)))
    record = dict(agentPem="fixture")
    actual = dict(id=broker.CATALOG["apps"][agent+"-of-8i"]["id"], slug=agent+"-of-8i")
    monkeypatch.setattr(broker, "assertion", lambda pem, app: "fixture")
    monkeypatch.setattr(broker, "github_api", lambda _: lambda *args: actual)
    assert projection.agent_signer(item, record, agent) == "fixture"
    actual["slug"] = "8i-agent"
    with pytest.raises(SystemExit):
        projection.agent_signer(item, record, agent)
    binding["name"] = "centurion-other-login"
    with pytest.raises(SystemExit):
        projection.agent_signer(item, record, agent)


def test_internal_draft_client_roles_and_revocation(monkeypatch):
    from unittest.mock import Mock
    ref = "re8ch/id-1461281689"
    slug = "solaris-of-8i"
    signing = Mock(return_value="assertion")
    monkeypatch.setattr(broker, "assertion", signing)
    install = dict(id=9, app_id=6208612, suspended_at=None,
                   account=dict(type="Organization", id=10, login="re8ch"),
                   permissions={k: "write" for k in ["issues", "actions", "contents", "pull_requests", "administration"]})
    auth = Mock(side_effect=[[install], {"token": "metadata"}, {"token": "scoped"}])
    meta = Mock(side_effect=[dict(repositories=[dict(full_name="re8ch/Emprico", owner={"id":10}, id=1461281689)]), None])
    scoped = Mock()
    clients = {"metadata": meta, "assertion": auth, "scoped": scoped}
    monkeypatch.setattr(broker, "github_api", clients.__getitem__)
    with pytest.raises(RuntimeError, match="send failed"):
        with broker.draft_client("centurion-solaris", "fake", {10}, ref) as (actor, api, repo):
            assert (actor, api, repo) == (slug, scoped, "re8ch/Emprico")
            raise RuntimeError("send failed")
    signing.assert_called_once_with("fake", 6208612)
    auth.assert_called_with("POST", "/app/installations/9/access_tokens", {
        "repository_ids": [1461281689],
        "permissions": dict(actions="read", contents="read", issues="read", pull_requests="write"),
    })
    meta.assert_called_with("DELETE", "/installation/token", None)
    scoped.assert_called_once_with("DELETE", "/installation/token", None)
    auth.side_effect = [[install], {"token": "metadata"}]
    meta.side_effect = [dict(repositories=[]), None]
    with pytest.raises(PermissionError):
        with broker.draft_client("centurion-solaris", "fake", {10}, "re8ch/id-1367237854"):
            pytest.fail("uninstalled repository must not receive a PR token")


@pytest.mark.parametrize("ref,key", [(None,"abc"),("centurion-unregistered","abc"),
                                     ("centurion-zenith",""), ("8i-agent","fake")])
def test_no_fallback_signer(monkeypatch, ref, key):
    monkeypatch.setattr(broker, "assertion", lambda *_: pytest.fail("unexpected signing attempt"))
    with pytest.raises(ValueError):
        broker.writer_api(ref, key)


def test_draft_endpoint_keeps_writer_inside_broker(monkeypatch):
    from contextlib import contextmanager
    import http.client
    import json
    import sys
    from types import SimpleNamespace
    from unittest.mock import Mock

    servers = []
    active = [False]
    target = "re8ch/id-1461281689"
    client = object()
    publish = Mock(return_value={"number": 53})

    class Server(broker.ThreadingHTTPServer):
        def __init__(self, address, handler):
            super().__init__(("127.0.0.1", 0), handler)
            servers.append(self)

    @contextmanager
    def draft(agent, key, orgs, scope):
        assert (agent, key, orgs, scope) == ("centurion-zenith", "agent-fixture", {3}, target)
        yield "zenith-of-8i", client, "re8ch/Emprico"

    monkeypatch.setenv("GITHUB_APP_SIGNING_PEM", "shared-fixture")
    monkeypatch.setenv("GITHUB_AGENT_SIGNING_PEM", "agent-fixture")
    monkeypatch.setenv("AGENT_TOWN_AGENT_REF", "centurion-zenith")
    monkeypatch.setenv("GITHUB_APP_ORG_IDS", "3")
    monkeypatch.setattr(broker, "ThreadingHTTPServer", Server)
    monkeypatch.setattr(broker, "draft_client", draft)
    monkeypatch.setitem(sys.modules, "product.github_apps.named_draft", SimpleNamespace(publish=publish))
    broker.start(lambda: not active[0])

    def ask(**extra):
        conn = http.client.HTTPConnection(*servers[0].server_address, timeout=5)
        try:
            conn.request("POST", "/draft", json.dumps({"repository": target, **extra}),
                         {"Host": "127.0.0.1:8768", "X-Centurion": "github"})
            response = conn.getresponse()
            return response.status, response.read()
        finally:
            conn.close()

    try:
        assert ask(issue=52, actor="other")[0] == 403
        for issue in (True, 0, -1, 2**31, "52"):
            assert ask(issue=issue)[0] == 403
        active[0] = True
        assert ask(issue=52)[0] == 403
        active[0] = False
        status, body = ask(issue=52)
        assert status == 200 and json.loads(body) == {"number": 53}
        publish.assert_called_once_with("zenith-of-8i", client, "re8ch/Emprico", target, 52)
    finally:
        servers[0].shutdown()
        servers[0].server_close()
