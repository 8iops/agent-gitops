from copy import deepcopy

import pytest

from product.github_apps.inspect_consumer import CATALOG, inspect


def lookup(**changes):
    app = deepcopy(CATALOG["apps"]["8i-agent"])
    item = dict(app, app_id=app["id"], app_slug="8i-agent", id=81, target_type="Organization",
                account={"login": "consumer", "id": 9}, repository_selection="selected",
                suspended_at=None)
    item.update(changes)

    def read(path):
        if path == "apps/8i-agent":
            return dict(app, owner={"login": CATALOG["vendor"]})
        return {"installations": [item], "total_count": 1}

    return read


def test_consumer_isolation():
    assert inspect("consumer", "8i-agent", lookup())["installation_id"] == 81
    with pytest.raises(ValueError):
        inspect("another", "8i-agent", lookup())


@pytest.mark.parametrize("change,state", [
    ({"app_id": 42}, "not-installed"),
    ({"repository_selection": "all"}, "scope-drift"),
    ({"permissions": {"contents": "write"}}, "scope-drift"),
    ({"events": ["push"]}, "scope-drift"),
    ({"suspended_at": "2026-12-13"}, "suspended"),
])
def test_installation_state(change, state):
    assert inspect("consumer", "8i-agent", lookup(**change))["state"] == state


def test_vendor_can_independently_consume_its_app():
    vendor = CATALOG["vendor"]
    account = {"login": vendor, "id": 11}
    result = inspect(vendor, "8i-agent", lookup(account=account))
    assert result["vendor"] == result["consumer"] == vendor
    assert result["product_repository"] == "8iops/agent-gitops"
    assert result["state"] == "installed"
    absent = inspect(vendor, "8i-agent", lookup(account=account, app_id=42))
    assert absent["state"] == "not-installed"
