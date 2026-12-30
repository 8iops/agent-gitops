from copy import deepcopy

import pytest

from product.github_apps import enterprise_workers as e


@pytest.fixture
def fleet(monkeypatch):
    orgs = [{"id": 334604670, "login": "8iops"}, {"id": 17, "login": "Second"}]
    clients = {name + "-of-8i": "client-" + name for name in e.APP_IDS}
    installs = {o["login"]: [] for o in orgs}
    writes = []
    apps = {slug: dict(e.CATALOG["apps"][slug], owner={"id":334604670},
                      client_id=cid, slug=slug) for slug, cid in clients.items()}
    monkeypatch.setattr(e.time, "sleep", lambda _:None)

    def item(slug, iid, selection):
        return dict(id=iid, app_slug="8iops/" + slug, client_id=clients[slug],
                    repository_selection=selection, permissions=apps[slug]["permissions"])
    installs["8iops"].append(item("zenith-of-8i", 8, "selected"))
    installs["8iops"].append(item("solaris-of-8i", 9, "all"))
    installs["Second"].append(dict(id=10, app_slug="unrelated", client_id="other"))

    def api(method, path, data):
        path = path.split("?")[0]
        if path.startswith("/apps/"):
            return apps[path.split("/")[-1]]
        if path == e.ROOT + "/installable_organizations":
            return deepcopy(orgs)
        org = path.split("/organizations/")[1].split("/")[0]
        if method == "GET":
            return deepcopy(installs[org])
        writes.append((method, path, data))
        assert data["repository_selection"] == "all"
        if method == "PATCH":
            assert org == "8iops" and path.endswith("/8/repositories")
            installs["8iops"][0]["repository_selection"] = "all"
        else:
            assert method == "POST" and set(data) == {"client_id", "repository_selection"}
            slug, = [s for s,cid in clients.items() if cid == data["client_id"]]
            iid = 100 + len(writes)
            installs[org].append(item(slug, iid, "all"))
            return dict(account=dict(id=next(o["id"] for o in orgs if o["login"] == org)),
                        app_id=apps[slug]["id"], id=iid)
    return locals()


def test_enterprise_all_idempotent(fleet):
    e.reconcile(fleet["api"], False)
    assert not fleet["writes"]
    e.reconcile(fleet["api"], True)
    assert len(fleet["writes"]) == 19
    assert len(fleet["installs"]["Second"]) == 11
    e.reconcile(fleet["api"], True)
    assert len(fleet["writes"]) == 19


@pytest.mark.parametrize("case", ["permissions", "suspended", "account", "foreign", "duplicate"])
def test_drift_fails_before_any_expansion(fleet, case):
    row = fleet["installs"]["8iops"][0]
    if case == "permissions":
        row["permissions"] = {}
    if case == "suspended":
        row["suspended_at"] = "today"
    if case == "account":
        fleet["apps"]["pulsar-of-8i"]["owner"] = {"id":999}
    if case == "foreign":
        row["client_id"] = "changed"
    if case == "duplicate":
        fleet["orgs"].append(fleet["orgs"][0])
    with pytest.raises(ValueError):
        e.reconcile(fleet["api"], True)
    assert not fleet["writes"]


def test_failed_readback_and_recovery(fleet):
    def transient(method, path, data):
        if method != "PATCH":
            return fleet["api"](method, path, data)
    with pytest.raises(ValueError):
        e.reconcile(transient, True)
    before = len(fleet["writes"])
    e.reconcile(fleet["api"], True)
    assert len(fleet["writes"]) - before == 11
