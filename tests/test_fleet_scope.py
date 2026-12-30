import hashlib
import pytest
from product.github_apps import fleet_scope as f


def test_fleet_scope(monkeypatch):
    orgs = [dict(id=i, login=f"org-{i}") for i in range(1, 26)]
    ids = sorted(str(x["id"]) for x in orgs)
    monkeypatch.setattr(f, "INVENTORY", hashlib.sha256(",".join(ids).encode()).hexdigest())
    state = {}
    writes = []
    def api(method, path, data):
        if path == "/apps/8i-agent":
            return dict(id=f.APP_ID, client_id=f.CLIENT, owner=dict(id=334604670), permissions=f.PERMS, events=[])
        if "installable_organizations" in path:
            return orgs
        n = int(path.split("org-")[1].split("/")[0])
        if method == "GET":
            return [dict(value=state[n])] if n in state else []
        if method == "PATCH":
            assert path.endswith(f"/installations/{n}/repositories")
            assert data == {"repository_selection": "all"}
            state[n]["repository_selection"] = "all"
            writes.append(n)
            return None
        assert method == "POST" and data == dict(client_id=f.CLIENT, repository_selection="all")
        writes.append(n)
        state[n] = dict(app_id=f.APP_ID, id=n, account=dict(id=n), app_slug=f.APP,
                        repository_selection="all", permissions=f.PERMS)
        return state[n]
    f.reconcile(api, False)
    assert not writes
    f.reconcile(api, True)
    f.reconcile(api, True)
    assert writes == list(range(1, 26))
    state[1]["repository_selection"] = "selected"
    state[25]["suspended_at"] = "today"
    with pytest.raises(ValueError):
        f.reconcile(api, True)
    assert len(writes) == 25
    state[25].pop("suspended_at")
    state[1]["permissions"] = dict(f.PERMS, issues="read")
    with pytest.raises(ValueError):
        f.reconcile(api, True)
    assert len(writes) == 25
    state[1]["permissions"] = f.PERMS
    f.reconcile(api, True)
    f.reconcile(api, True)
    assert writes[25:] == [1]
    orgs.pop()
    with pytest.raises(ValueError):
        f.reconcile(api, True)
