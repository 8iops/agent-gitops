from copy import deepcopy
from dataclasses import replace
from unittest.mock import Mock

import pytest

from product.github_apps.consumer_policy import Authorities, Binding, Principal, Read, allows_read
from product.github_apps.inspect_consumer import CATALOG, inspect


def lookup(**changes):
    app = deepcopy(CATALOG["apps"]["8i-agent"])
    item = dict(app, app_id=app["id"], app_slug="8i-agent", id=81, target_type="Organization",
                account={"login": "consumer", "id": 9}, repository_selection="selected",
                suspended_at=None)
    item.update(changes)

    def read(path):
        if path == "apps/8i-agent":
            return dict(app, owner={"login": CATALOG["app_owner"]})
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


def test_app_owner_can_independently_consume_its_app():
    app_owner = CATALOG["app_owner"]
    account = {"login": app_owner, "id": 11}
    result = inspect(app_owner, "8i-agent", lookup(account=account))
    assert result["app_owner"] == result["consumer"] == app_owner
    assert result["product_repository"] == "8iops/agent-gitops"
    assert result["state"] == "installed"
    absent = inspect(app_owner, "8i-agent", lookup(account=account, app_id=42))
    assert absent["state"] == "not-installed"


BINDING = Binding(9, 81, "https://id.example.org", "agent", "tenant-a",
                  10, "a" * 40, "policy/agent.yaml")
READ = Read(11, "b" * 40, "src/main.rs")
USER = Principal(BINDING.issuer, BINDING.audience, BINDING.tenant, "person", 4102444800)


@pytest.fixture
def authorities():
    checks = Mock(spec=Authorities)
    checks.authenticate.return_value = USER
    checks.github_read.return_value = True
    checks.policy_read.return_value = True
    return checks


def test_exact_read(authorities):
    assert allows_read(BINDING, READ, authorities)
    authorities.github_read.assert_called_once_with(BINDING, READ)
    authorities.policy_read.assert_called_once_with(BINDING, USER, READ)


@pytest.mark.parametrize("change", [
    {"issuer": "https://other.example.org"}, {"tenant": "tenant-b"},
    {"audience": "other"}, {"subject": ""}, {"expires_at": 1},
])
def test_identity_boundary(authorities, change):
    authorities.authenticate.return_value = replace(USER, **change)
    assert not allows_read(BINDING, READ, authorities)
    authorities.github_read.assert_not_called()


@pytest.mark.parametrize("check", ["github_read", "policy_read"])
def test_independent_grants(authorities, check):
    getattr(authorities, check).return_value = False
    assert not allows_read(BINDING, READ, authorities)


def test_unbound_and_unpinned_reads(authorities):
    assert not allows_read(None, READ, authorities)
    assert not allows_read(replace(BINDING, policy_revision="main"), READ, authorities)
    for path in ("/absolute", "a/../b", "a//b", "a/%2e%2e/b", "*"):
        assert not allows_read(BINDING, replace(READ, path=path), authorities)
    authorities.authenticate.assert_not_called()


def test_issue_permission_is_per_installation():
    spec = CATALOG["apps"]["8i-agent"]
    baseline = dict(spec["permissions"], issues="read")
    read = inspect("consumer", "8i-agent", lookup(permissions=baseline))
    assert read["state"] == "installed" and read["issues"] == "read"
    assert inspect("consumer", "8i-agent", lookup())["issues"] == "write"
    baseline["contents"] = "write"
    assert inspect("consumer", "8i-agent", lookup(permissions=baseline))["state"] == "scope-drift"
