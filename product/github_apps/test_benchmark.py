from product.github_apps.avatars import agents
from product.github_apps.capabilities import CATALOG, overlay, plan


def test_benchmark_apps_are_not_production_workers():
    fixtures = {s: a for s, a in CATALOG["apps"].items() if a.get("benchmark")}
    assert set(fixtures) == {"courier-of-8i", "host-of-8i", "scout-of-8i"}
    assert len({a["id"] for a in fixtures.values()}) == 3
    assert set(fixtures).isdisjoint(dict(agents(CATALOG)))
    for slug, app in fixtures.items():
        assert app["events"] == []
        assert app["permissions"] == {
            "issues": "write", "discussions": "write", "pull_requests": "write",
            "metadata": "read", "organization_projects": "write",
        }
        inventory = [dict(app=slug, app_id=app["id"], permissions=app["permissions"],
                          selection="selected", suspended=False)]
        assert overlay(inventory, "8i") == []
        assert not any(op["candidates"] for op in plan(inventory, "8i").values())
