from product.github_apps import worker_scope as w
import pytest


def test_worker_scope(monkeypatch):
    repos = [{"id": i, "full_name": "re8ch/r" + str(i)} for i in w.PRODUCTS | {12}]
    installs = []
    created = []
    def api(method, path, data):
        if method == "POST":
            assert data["repository_selection"] == "selected"
            expected = w.PRODUCTS if data["client_id"] in ("zenith-of-8i", "solaris-of-8i") else w.PRODUCTS - {w.MOBILE}
            assert set(data["repositories"]) == {"r" + str(i) for i in expected}
            created.append(data["client_id"])
            slug = created[-1]
            obj = dict(w.CATALOG["apps"][slug], app_slug=slug, app_id=w.CATALOG["apps"][slug]["id"],
                       client_id=slug, repository_selection="selected", account=dict(id=w.ORG))
            installs.append(obj)
            return obj
        assert method == "GET"
        route = path.split("?")[0]
        if route.startswith("/apps/"):
            slug = route.split("/")[-1]
            return dict(w.CATALOG["apps"][slug], owner=dict(login="8iops",id=334604670),client_id=slug,events=[])
        if route.endswith("/accessible_repositories"): return repos
        if route.endswith("/repositories"): return [r for r in repos if r["id"] != 12]
        if route == w.INSTALLS: return installs
        assert route.endswith("/installable_organizations")
        return [dict(id=w.ORG,login="re8ch")]
    w.reconcile(api, False)
    assert not created
    w.reconcile(api, True)
    w.reconcile(api, True)
    assert len(created) == 10
    repos.clear()
    with pytest.raises(ValueError): w.reconcile(api, True)
