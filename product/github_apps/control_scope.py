"""Recover the approved control repository selection without changing App permissions."""
import hashlib
import json
import os

from .centurion import resolve, writer_api
from .fleet_scope import ROOT, rows
from .installer import CATALOG, Grant, github_api, require, transition

ORG = 334604670
REPO = 1435935941
NAME = "8iops/agent-gitops"
AGENTS = {"zenith": 6208614, "solaris": 6208612}
PERMISSIONS = "07dc3c7f5225e6a7e2ef0ccdc4d1d9678ff8f31a80879694de2b866dade7234a"
INSTALLS = ROOT + "/organizations/8iops/installations"


def reconcile(api, apply):
    available = ROOT + "/installable_organizations/8iops/accessible_repositories"
    require([r["id"] for r in rows(api, available) if r["full_name"] == NAME] == [REPO])
    installs = list(rows(api, INSTALLS))
    for agent, app_id in AGENTS.items():
        slug = agent + "-of-8i"
        spec = CATALOG["apps"][slug]
        app = api("GET", "/apps/" + slug, None)
        rights = spec["permissions"]
        require(app["id"] == app_id == spec["id"] and app["owner"]["id"] == ORG
                and app["permissions"] == rights and app["events"] == []
                and hashlib.sha256(json.dumps(rights, sort_keys=True).encode()).hexdigest() == PERMISSIONS)
        match = [i for i in installs if i["app_slug"].split("/")[-1] == slug or i.get("app_id") == app_id]
        require(len(match) <= 1)
        if match:
            item = match[0]
            require(item["app_slug"].split("/")[-1] == slug and item.get("app_id", app_id) == app_id
                    and not item.get("suspended_at") and item["permissions"] == rights
                    and item["repository_selection"] in ("selected", "all"))
            if item["repository_selection"] == "all":
                require(item.get("app_id", app_id) == app_id and item.get("client_id", app["client_id"]) == app["client_id"]
                        and (item.get("app_id") == app_id or item.get("client_id") == app["client_id"]))
                print(agent, "covered by enterprise installation", flush=True)
                continue
        else:
            # Reinstalling a deliberately removed identity needs explicit owner dispatch.
            require(os.getenv("GITHUB_EVENT_NAME") == "workflow_dispatch")
        print(agent, "verify" if match else "join", NAME, flush=True)
        if not apply:
            continue
        extra = tuple((k, v) for k, v in rights.items() if k not in ("metadata", "issues"))
        grant = Grant("8iops", ORG, slug, app_id, app["client_id"], ("agent-gitops",),
                      "write", "re8ch", extra)
        if match:
            install_id = item["id"]
        else:
            install_id = transition(grant, "join", api)["installation_id"]
        # Do not remove other grants, accept upgrades, or silently adopt a wider installation.
        transition(grant, "repositories", api, install_id,
                   previous={}, desired={"agent-gitops": REPO})
        print(agent, "verified", NAME, flush=True)


def probe(agent):
    require(agent in AGENTS and os.environ["GITHUB_REPOSITORY"] == NAME
            and os.environ["GITHUB_REF"] == "refs/heads/main")
    slug, auth = writer_api("centurion-" + agent, os.environ.pop("APP_SIGNING_PEM"))
    lease = resolve(auth, {ORG}, NAME, True, slug=slug)
    api = github_api(lease["token"])
    try:
        require(lease["actor"] == agent + "-of-8i[bot]")
        root = "/repos/" + NAME
        require(api("GET", root, None)["id"] == REPO)
        result = api("GET", root + "/issues?state=open&labels=agent%3Aworking&per_page=100&page=1", None)
        require(isinstance(result, list))
        print(lease["actor"], "poll verified", REPO, len(result))
    finally:
        api("DELETE", "/installation/token", None)
