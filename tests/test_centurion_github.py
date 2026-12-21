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
