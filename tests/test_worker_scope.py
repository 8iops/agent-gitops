from product.github_apps import worker_scope as w
import pytest


def test_worker_scope(monkeypatch):
    import json
    requested = {1001, 1002, 1003, 1004, 1005}
    org = 9012
    monkeypatch.setenv("WORKER_TARGETS", json.dumps([dict(repository=f"another/r{i}",id=i) for i in requested]))
    repos = [{"id": i, "full_name": "another/r" + str(i)} for i in requested | {12}]
    installs = []
    created = []
    def api(method, path, data):
        if method == "POST":
            assert data["repository_selection"] == "selected"
            expected = requested
            assert set(data["repositories"]) == {"r" + str(i) for i in expected}
            created.append(data["client_id"])
            slug = created[-1]
            obj = dict(w.CATALOG["apps"][slug], app_slug=slug, app_id=w.CATALOG["apps"][slug]["id"],
                       client_id=slug, repository_selection="selected", account=dict(id=org))
            installs.append(obj)
            return obj
        assert method == "GET"
        route = path.split("?")[0]
        if route.startswith("/apps/"):
            slug = route.split("/")[-1]
            return dict(w.CATALOG["apps"][slug], owner=dict(login="8iops",id=334604670),client_id=slug,events=[])
        if route.endswith("/accessible_repositories"): return repos
        if route.endswith("/repositories"): return [r for r in repos if r["id"] != 12]
        if route == w.ROOT + "/organizations/another/installations": return installs
        assert route.endswith("/installable_organizations")
        return [dict(id=org,login="another")]
    w.reconcile(api, False)
    assert not created
    w.reconcile(api, True)
    w.reconcile(api, True)
    assert len(created) == 10
    for install in installs:
        install.pop("app_id")
    w.reconcile(api, True)
    assert len(created) == 10
    installs[0]["client_id"] = "different"
    with pytest.raises(ValueError):
        w.reconcile(api, True)
    repos.clear()
    with pytest.raises(ValueError): w.reconcile(api, True)


def test_installer_accepts_only_matching_read_app_demand(monkeypatch):
    from product.github_apps import worker_demand as d
    import json
    repo = dict(id=151, full_name="Another/Business", owner=dict(id=938),
                open_issues_count=1, default_branch="main")
    install = dict(id=111, app_id=d.CATALOG["apps"]["8i-agent"]["id"], suspended_at=None,
                   account=dict(id=938, type="Organization", login="Another"))
    revoked = []
    def auth(method, path, data):
        if method == "GET":
            return [install]
        assert data == {"permissions": {"contents":"read", "issues":"read"}}
        return {"token":"fixture"}
    def api(method, path, data):
        if method == "DELETE":
            revoked.append(path)
        elif path.startswith("/installation/"):
            return {"repositories":[repo], "total_count":1}
        elif path.endswith("/branches/main"):
            return {"protected":True}
        elif path.startswith("/repos/"):
            return [{"number":123}]
        elif "/accessible_repositories?" in path:
            return [repo]
        else:
            return [dict(id=938, login="Another")]
    monkeypatch.setattr(d, "github_api", lambda token: api)
    monkeypatch.delenv("WORKER_TARGETS", raising=False)
    def reject(*args):raise ValueError()
    assert d.discover(auth, {938}, reject) == {}
    demand = json.dumps(d.discover(auth, {938}, lambda *args: "valid"))
    assert "Another" not in demand and "Business" not in demand and len(revoked)==2
    monkeypatch.setenv("WORKER_DEMAND", demand)
    assert w.requested(api) == {("Another",938,a):{"Business":151} for a in w.WORKERS}
    repo["id"] += 1
    with pytest.raises(ValueError):w.requested(api)


def test_ineligible_demand():
    from product.github_apps import worker_demand as d
    repo = dict(id=151, full_name="Another/Business", owner=dict(id=938),
                open_issues_count=1, default_branch="main")
    for field in ("archived", "fork", "disabled"):
        assert not d.eligible(None, {**repo,field:True}, None)
    assert not d.eligible(lambda *args: {"protected":False}, repo, lambda *args: "valid")
    assert not d.eligible(lambda m,p,b: {"protected":True} if p.endswith("/main")
                          else [{"pull_request":{}}], repo, lambda *args: "valid")
