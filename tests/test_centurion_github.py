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
    assert broker.resolve(auth, {4}, "") == []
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
    assert broker.resolve(auth, {3}, "") == []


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
