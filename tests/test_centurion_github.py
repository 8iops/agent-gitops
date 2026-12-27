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
    for write in (False, True):
        broker.resolve(auth, {3}, "org/repo", write)
        assert requests[-1] == {"repository_ids": [123],
                                "permissions": {"contents": "read", "issues": "write" if write else "read"}}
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
    monkeypatch.setattr(broker, "ThreadingHTTPServer", Server)
    monkeypatch.setattr(broker, "assertion", lambda *_: "test-only")
    monkeypatch.setattr(broker, "github_api", lambda token: None)
    monkeypatch.setattr(broker, "resolve", lambda auth, orgs, target, write: granted.append(write) or [])
    working = [True]
    broker.start(lambda: not working[0])

    def ask(write):
        client = http.client.HTTPConnection(*servers[0].server_address, timeout=5)
        client.request("POST", "/", json.dumps(dict(repository="org/repo", write=write)),
                       {"Host": "127.0.0.1:8768", "X-Centurion": "github"})
        return client.getresponse().status

    try:
        assert (ask(True), ask(False), granted) == (403, 200, [False])
        working[0] = False
        assert (ask(True), granted) == (200, [False, True])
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
