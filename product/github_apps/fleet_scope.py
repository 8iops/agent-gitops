"""Pinned enterprise fleet installation. Never uninstall or resume suspended Apps."""
import hashlib
import json
import os
import sys
from .hosted import assertion
from .installer import github_api, require

APP = "8i-agent"
CLIENT = "Iv23li7Xf9zpm4bQd9wM"
APP_ID = 6194883
INVENTORY = "da706aca9d9ff57519b16601219732d29498e0fe07bc3ece26d290686b0ac2b3"
ROOT = "/enterprises/re8ch/apps"
PERMS = dict(contents="read", actions="read", metadata="read", discussions="read",
             pull_requests="read", issues="write")


def rows(api, path):
    for page in range(1, 101):
        batch = api("GET", f"{path}?per_page=100&page={page}", None)
        require(isinstance(batch, list))
        yield from (r.get("value", r) for r in batch)
        if len(batch) < 100:
            return
    raise ValueError("incomplete enterprise listing")


def current(api, path):
    matches = [x for x in rows(api, path) if x["app_slug"].split("/")[-1] == APP or x.get("app_id") == APP_ID]
    if not matches:
        return None
    require(len(matches) == 1)
    x = matches[0]
    require(x["app_slug"].split("/")[-1] == APP and not x.get("suspended_at"))
    require(x.get("app_id", APP_ID) == APP_ID and x.get("client_id", CLIENT) == CLIENT)
    require(x["permissions"] in (PERMS, dict(PERMS, issues="read")) and not x.get("events"))
    require(x["repository_selection"] in ("selected", "all"))
    return x


def reconcile(api, apply):
    import re
    app = api("GET", "/apps/" + APP, None)
    require(app["id"] == APP_ID and app["client_id"] == CLIENT and app["owner"]["id"] == 334604670)
    require(app["permissions"] == PERMS and app["events"] == [])
    orgs = list(rows(api, ROOT + "/installable_organizations"))
    ids = sorted(str(o["id"]) for o in orgs)
    require(len(set(ids)) == len(orgs) == 25 and hashlib.sha256(",".join(ids).encode()).hexdigest() == INVENTORY)
    plan = []
    for org in orgs:
        require(re.fullmatch("[a-zA-Z0-9-]+", org["login"]))
        path = ROOT + "/organizations/" + org["login"] + "/installations"
        plan.append((org["id"], path, current(api, path)))
    def complete(x):
        return bool(x and x["permissions"] == PERMS and x["repository_selection"] == "all")
    print("inventory", len(plan), "already complete", sum(complete(x) for _, _, x in plan), flush=True)
    if not apply:
        return
    updated = 0
    for org_id, path, old in plan:
        if complete(old):
            continue
        require(current(api, path) == old)
        if old:
            require(old["permissions"] == PERMS and old["repository_selection"] == "selected")
            require(type(old["id"]) is int and old["id"] > 0)
            expected = old["id"]
            api("PATCH", f"{path}/{expected}/repositories", {"repository_selection": "all"})
        else:
            result = api("POST", path, {"client_id": CLIENT, "repository_selection": "all"})
            require(result["account"]["id"] == org_id and result["app_id"] == APP_ID)
            expected = result["id"]
        check = current(api, path)
        if complete(check) and check["id"] == expected:
            updated += 1
    print("verified changes", updated, flush=True)
    require(all(complete(current(api, path)) for _, path, _ in plan))


def main(handler=None):
    require(os.environ["GITHUB_REPOSITORY"] == "8iops/agent-gitops" and os.environ["GITHUB_REF"] == "refs/heads/main")
    binding = json.loads(os.environ.pop("APP_BINDING"))
    require(binding["enterprise"] == "re8ch" and binding["slug"] == "8i-installer")
    auth = github_api(assertion(os.environ.pop("APP_SIGNING_PEM"), binding["app_id"]))
    path = "/app/installations/" + str(int(binding["installation_id"]))
    install = auth("GET", path, None)
    require(install["app_id"] == binding["app_id"] and install["target_type"] == "Enterprise")
    require(install["account"].get("slug", install["account"].get("login")) == "re8ch" and not install["suspended_at"])
    api = github_api(auth("POST", path + "/access_tokens", {})["token"])
    try:
        run = handler or reconcile
        if handler is None and os.getenv("ENTERPRISE_WORKERS") == "true":
            require(os.getenv("GITHUB_EVENT_NAME") == "workflow_dispatch"
                    and os.getenv("GITHUB_ACTOR") == "Woomou" and os.getenv("WORKER_SCOPE") != "true"
                    and not os.getenv("WORKER_DEMAND") and os.getenv("WORKER_TARGETS", "[]") == "[]")
            from .enterprise_workers import reconcile as run
        elif handler is None and os.getenv("WORKER_SCOPE") == "true":
            from .worker_scope import reconcile as run
        run(api, os.environ.get("APPLY_SCOPE") == "true")
    finally:
        api("DELETE", "/installation/token", None)


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        import traceback
        sys.exit(f"Fleet scope failed at {[f.lineno for f in traceback.extract_tb(exc.__traceback__) if f.filename.endswith(('fleet_scope.py', 'worker_scope.py', 'installer.py', 'enterprise_workers.py'))]}: {type(exc).__name__}")
