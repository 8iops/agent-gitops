import pytest

from product.github_apps import control_scope as c


@pytest.fixture
def fixture(monkeypatch):
    monkeypatch.setenv("GITHUB_EVENT_NAME", "workflow_dispatch")
    repos = [{"id": c.REPO, "full_name": c.NAME}]
    installs, calls, selected = [], [], {}

    def api(method, path, data):
        path = path.split("?")[0]
        if method != "GET":
            calls.append((method, path, data))
        if method == "POST":
            assert path == c.INSTALLS
            assert data["repository_selection"] == "selected" and data["repositories"] == ["agent-gitops"]
            slug = data["client_id"]
            i = len(installs)+1
            item = dict(c.CATALOG["apps"][slug], app_slug=slug, app_id=c.CATALOG["apps"][slug]["id"],
                        client_id=slug, id=i, repository_selection="selected", account=dict(id=c.ORG))
            installs.append(item)
            selected[i] = list(repos)
            return item
        if method == "PATCH":
            assert path.endswith("/repositories/add") and data == {"repositories": ["agent-gitops"]}
            selected[int(path.split("/")[-3])] = list(repos)
            return
        assert method == "GET"
        if path.startswith("/apps/"):
            slug = path.split("/")[-1]
            return dict(c.CATALOG["apps"][slug], owner=dict(login="8iops", id=c.ORG), client_id=slug)
        if path.endswith("/accessible_repositories"): return repos
        if path.endswith("/repositories"): return selected[int(path.split("/")[-2])]
        if path == c.INSTALLS: return installs
        assert path.endswith("/installable_organizations")
        return [dict(id=c.ORG, login="8iops")]
    return locals()


def test_control_reconcile(fixture, monkeypatch):
    api = fixture["api"]
    c.reconcile(api, False)
    assert not fixture["calls"]
    c.reconcile(api, True)
    monkeypatch.setenv("GITHUB_EVENT_NAME", "schedule")
    c.reconcile(api, True)
    assert len(fixture["calls"]) == 2
    fixture["selected"][2] = []
    c.reconcile(api, True)
    assert [r[0] for r in fixture["calls"]] == ["POST", "POST", "PATCH"]


@pytest.mark.parametrize("condition", ["suspended", "rights", "absent", "repo", "wider"])
def test_never_widen_or_override_admin(fixture, monkeypatch, condition):
    api = fixture["api"]
    c.reconcile(api, True)
    monkeypatch.setenv("GITHUB_EVENT_NAME", "schedule")
    item = fixture["installs"][0]
    if condition == "suspended": item["suspended_at"] = "now"
    if condition == "rights": item["permissions"] = {}
    if condition == "absent": fixture["installs"].clear()
    if condition == "repo": fixture["repos"].clear()
    if condition == "wider": fixture["selected"][1].append(dict(id=1, full_name="8iops/other"))
    with pytest.raises(ValueError):
        c.reconcile(api, True)
    assert len(fixture["calls"]) == 2


def test_leave_existing_enterprise_installation_intact(fixture):
    c.reconcile(fixture["api"], True)
    for row in fixture["installs"]:
        row["repository_selection"] = "all"
    c.reconcile(fixture["api"], True)
    assert len(fixture["calls"]) == 2
