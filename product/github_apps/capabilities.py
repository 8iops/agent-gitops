"""Portable GitHub operation profiles. Discovery is never an execution grant."""
import argparse
import json
import re
from dataclasses import dataclass
from urllib.parse import quote

from .discover import discover
from .inspect_consumer import CATALOG


@dataclass(frozen=True)
class Operation:
    decision: str
    providers: tuple[str, ...]
    permissions: tuple[str, ...]
    check: str = "repository"


def operation(owner, permissions, fallback="", check="repository"):
    providers = fallback or ("agent collaboration" if owner == "collaboration" else owner)
    return Operation(owner, tuple(providers.split()), tuple(permissions.split()), check)


OPS = {
    "discussion.edit": operation("collaboration", "discussions", check="discussions_enabled"),
    "wiki.edit": operation("collaboration", "contents", "agent delivery", "wiki_git_push"),
    "code.push": operation("agent", "contents"),
    "pr.review": operation("collaboration", "pull_requests"),
    "project.item": operation("collaboration", "organization_projects", check="project_access"),
    "project.draft": operation("collaboration", "organization_projects", check="project_access"),
    "actions.dispatch": operation("delivery", "actions", check="workflow_dispatch"),
    "pages.build": operation("delivery", "pages", check="pages_enabled"),
    "merge": operation("delivery", "contents", check="merge_policy"),
    "release.publish": operation("delivery", "contents", check="release_policy"),
    "package.publish": operation("delivery", "packages actions", check="registry_workflow"),
    "reconcile": operation("delivery", "actions", check="approved_workflow"),
    "environment.variables": operation("delivery", "environments"),
    "environment.configure": operation("delivery", "administration", "governance"),
    "security.alerts": operation("security", "security_events"),
    "ruleset.repository": operation("security", "administration", "security governance"),
    "ruleset.organization": operation("security", "organization_administration", "security governance"),
    "organization.variables": operation("governance", "organization_actions_variables"),
    "repository.variables": operation("governance", "actions_variables", "agent governance"),
    "enterprise.variables": operation("governance", "", check="enterprise_authority"),
    "maintenance.check": operation("maintenance", "actions"),
    "agent.task": operation("developer-ai", "agent_tasks", "agent developer-ai governance"),
    "agent.variables": operation("developer-ai", "agent_variables", "agent developer-ai"),
    "quality.report": operation("delivery", "code_quality", "agent delivery"),
    "issue.fields": operation("governance", "issue_fields", "agent governance"),
    "issue.types": operation("governance", "issue_types", "agent governance"),
    "members.read": operation("governance", "members", "agent governance"),
    "checks.report": operation("delivery", "checks", "agent delivery"),
    "commit.status": operation("delivery", "statuses", "agent delivery"),
    "deployment.report": operation("delivery", "deployments", "agent delivery"),
    "artifact.attest": operation("delivery", "attestations artifact_metadata", "agent delivery"),
    "queue.manage": operation("delivery", "merge_queues", "agent collaboration"),
    "workflow.edit": operation("delivery", "workflows contents", check="workflow_review"),
}
for kind in ("issue", "sub_issue"):
    for verb in ("create", "edit", "close"):
        OPS[f"{kind}.{verb}"] = operation("collaboration", "issues")


def blueprint():
    """Generate permission requests for new installations, never clone secrets or hooks."""
    profiles = {}
    for op in OPS.values():
        for provider in op.providers:
            if set(op.permissions) & {"administration", "organization_administration", "workflows"}:
                continue
            profiles.setdefault(provider, {}).update(dict.fromkeys(op.permissions, "write"))
    profiles["agent"].update(dict.fromkeys(
        ("issues", "discussions", "pull_requests", "organization_projects", "pages", "actions",
         "packages", "environments"), "write"))
    for role in ("agent", "governance"):
        profiles[role]["members"] = "read"
    return dict(profiles, installer={"enterprise_organization_installations": "write",
                                     "enterprise_organization_installation_repositories": "write"})


def agent_manifest(name):
    """Generate the registration request without granting a consumer installation."""
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9-]{0,26}", name):
        raise ValueError("invalid bot name")
    return {"name": "8i " + name, "url": "https://8iops.github.io/agent-gitops/",
            "public": True, "hook_attributes": {"active": False},
            "default_events": [], "default_permissions": blueprint()["agent"]}


def covers(actual, required):
    return actual in (required, "admin") or (actual == "write" and required == "read")


def overlay(inventory, prefix):
    """Return additive permission proposals. Never replace existing App settings."""
    profiles = blueprint()
    rows = []
    for app in inventory:
        slug = app["app"]
        role = slug.removeprefix(prefix + "-") if slug.startswith(prefix + "-") else None
        if CATALOG["apps"].get(slug, {}).get("benchmark"):
            continue
        if slug in CATALOG["apps"] and slug != "8i-agent":
            role = "agent"
        if role not in profiles or role in ("installer", None) or app["suspended"]:
            continue
        needed = {k: v for k, v in profiles[role].items()
                  if not covers(app["permissions"].get(k), v)}
        rows.append({"app": slug, "app_id": app["app_id"], "role": role,
                     "selection": app["selection"], "proposed_additions": needed})
    return rows


def plan(inventory, prefix):
    """Recognize naming conventions for review only. Never use a slug as authorization."""
    roles = {prefix + "-" + role: role for role in blueprint() if role not in ("agent", "installer")}
    roles.update({slug: "agent" for slug, spec in CATALOG["apps"].items()
                  if slug != "8i-agent" and not spec.get("benchmark")})
    matches = {roles[a["app"]]: a for a in inventory if a["app"] in roles
               and not a["suspended"] and roles[a["app"]] != "agent"}
    result = {}
    for name, op in OPS.items():
        candidates = []
        for a in inventory:
            role = roles.get(a["app"])
            if a["suspended"] or role not in op.providers or not op.permissions:
                continue
            if all(covers(a["permissions"].get(k), "read" if k == "members" else "write")
                   for k in op.permissions):
                candidates.append(a["app"])
        result[name] = {"decision": op.decision, "candidates": candidates,
                        "decision_provider": matches.get(op.decision, {}).get("app"),
                        "requires": op.check, "authorized": False}
    return result


# Administrative tokens stay in the existing provider. Only named endpoints can
# cross this boundary, never a user-supplied HTTP method, URL or raw token.
def admin_request(operation_name, org, repo, target=None):
    for part in (org, repo):
        if not re.fullmatch(r"[A-Za-z0-9_-][A-Za-z0-9_.-]*", part):
            raise ValueError("invalid scope")
    if operation_name == "environment.configure":
        if not isinstance(target, str) or not target.strip() or target in (".", "..") or any(c in target for c in "/\\%") or not target.isprintable():
            raise ValueError("invalid environment")
        return "PUT", f"/repos/{org}/{repo}/environments/{quote(target, safe='')}"
    if operation_name not in ("ruleset.organization", "ruleset.repository"):
        raise ValueError("unsupported administrative operation")
    base = f"/orgs/{org}" if operation_name == "ruleset.organization" else f"/repos/{org}/{repo}"
    if target is None:
        return "POST", base + "/rulesets"
    if type(target) is not int or target <= 0:
        raise ValueError("invalid ruleset")
    return "PUT", f"{base}/rulesets/{target}"


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("organization", nargs="?")
    parser.add_argument("--prefix", default="8i")
    parser.add_argument("--agent")
    args = parser.parse_args()
    if args.agent:
        report = agent_manifest(args.agent)
    elif args.organization:
        apps = discover(args.organization)
        report = {"operations": plan(apps, args.prefix), "review": overlay(apps, args.prefix)}
    else:
        report = blueprint()
    print(json.dumps(report, indent=2, sort_keys=True))
