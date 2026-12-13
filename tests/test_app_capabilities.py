import pytest

from product.github_apps.capabilities import OPS, admin_request, blueprint, plan


def provider(name, **permissions):
    return {"app": name, "permissions": permissions, "suspended": False}


def test_clean_install_is_portable():
    profiles = blueprint()
    assert profiles["installer"] == {"enterprise_organization_installations": "write",
                                     "enterprise_organization_installation_repositories": "write"}
    assert all(not (set(p) & {"administration", "organization_administration", "secrets", "workflows"})
               for p in profiles.values())
    assert all(not v["candidates"] and not v["authorized"] for v in plan([], "sample").values())
    assert not any("delete" in k for k in OPS)


def test_providers_have_distinct_roles():
    providers = [provider("co-security", security_events="write"),
                 provider("co-governance", administration="write", organization_administration="write"),
                 provider("co-delivery", contents="write", actions="write", packages="write"),
                 provider("8i-pulsar", issues="read", contents="write"),
                 provider("8i-redshift", issues="write", discussions="write")]
    p = plan(providers, "co")
    assert p["ruleset.repository"]["decision_provider"] == "co-security"
    assert p["ruleset.repository"]["candidates"] == ["co-governance"]
    assert p["environment.configure"]["candidates"] == ["co-governance"]
    assert p["issue.close"]["candidates"] == ["8i-redshift"]
    assert p["release.publish"]["candidates"] == ["co-delivery"]
    assert p["wiki.edit"]["requires"] == "wiki_git_push"
    assert not any(row["authorized"] for row in p.values())
    providers[1]["suspended"] = True
    assert not plan(providers, "co")["ruleset.repository"]["candidates"]


@pytest.mark.parametrize("name,target", [
    ("repository.delete", None), ("ruleset.organization", "../"), ("ruleset.repository", False),
    ("environment.configure", ".."), ("environment.configure", "dev/../prod"),
    ("environment.configure", "%2f"), ("environment.configure", "prod\n"),
])
def test_reject_admin_escape(name, target):
    with pytest.raises(ValueError):
        admin_request(name, "team", "repo", target)


def test_admin_routes():
    assert admin_request("ruleset.organization", "team", "repo", 42) == ("PUT", "/orgs/team/rulesets/42")
    assert admin_request("ruleset.repository", "team", "repo") == ("POST", "/repos/team/repo/rulesets")
    assert admin_request("environment.configure", "team", "repo", "prod eu") == (
        "PUT", "/repos/team/repo/environments/prod%20eu")


def test_overlay_never_replaces_provider_or_expands_repositories():
    from product.github_apps.capabilities import overlay
    app = dict(provider("co-delivery", contents="write", secrets="write"),
               app_id=15, selection="selected")
    rows = overlay([app], "co")
    assert rows[0]["selection"] == "selected"
    assert "contents" not in rows[0]["proposed_additions"]
    assert "secrets" not in rows[0]["proposed_additions"]
    assert rows[0]["proposed_additions"]["actions"] == "write"
    assert overlay([app], "other") == []


def test_installer_requires_explicit_grant_for_each_extra_permission(monkeypatch):
    from product.github_apps.installer import CATALOG, Grant, transition
    from unittest.mock import Mock
    monkeypatch.setitem(CATALOG["apps"], "role", {"id": 77, "permissions": {"contents": "write"}})
    for permission in ("administration", "secrets", "workflows", "pages"):
        api = Mock()
        with pytest.raises(ValueError):
            transition(Grant("team", 7, "role", 77, "client", ("repo",), "write", "co",
                             ((permission, "write"),)), "join", api)
        api.assert_not_called()


def test_registration_covers_active_role_catalog():
    from product.github_apps.capabilities import CATALOG, agent_manifest
    request = agent_manifest("Example")
    assert len(request["default_permissions"]) == 22
    assert request["default_permissions"]["members"] == "read"
    assert request["default_events"] == []
    for slug in ("8i-pulsar", "8i-redshift"):
        assert CATALOG["apps"][slug]["permissions"].items() <= dict(
            request["default_permissions"], metadata="read").items()


def test_agent_task_and_membership_never_imply_unrestricted_delivery():
    agent = provider("8i-redshift", **blueprint()["agent"])
    p = plan([agent], "vendor")
    for action in ("members.read", "agent.task", "issue.fields", "issue.types", "checks.report",
                   "artifact.attest", "agent.variables", "quality.report", "deployment.report",
                   "commit.status", "queue.manage", "repository.variables"):
        assert p[action]["candidates"] == ["8i-redshift"]
        assert not p[action]["authorized"]
    for action in ("ruleset.repository", "workflow.edit", "release.publish", "merge"):
        assert not p[action]["candidates"]
    assert not plan([provider("8i-redshift", agent_tasks="read")], "vendor")["agent.task"]["candidates"]
