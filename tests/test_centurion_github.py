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
