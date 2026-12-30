"""Reconcile requested named App installations against the enterprise inventory."""
from dataclasses import replace
import json
import os
import re

from .fleet_scope import ROOT, rows
from .installer import CATALOG, Grant, require, transition
from .owner_identity import WORKERS
from .worker_demand import digest


def requested(api):
    # Only trusted, main-branch installer dispatch supplies approved targets.
    targets = json.loads(os.environ.get("WORKER_TARGETS") or "[]")
    require(type(targets) is list)
    demand = json.loads(os.environ.get("WORKER_DEMAND") or "{}")
    require(type(demand) is dict and not (targets and demand))
    if not targets and not demand:
        return {}
    orgs = {o["login"].lower(): o for o in rows(api, ROOT + "/installable_organizations")}
    groups = {}
    for row in targets:
        require(type(row) is dict and type(row.get("id")) is int and row["id"] > 0)
        require(re.fullmatch(r"[A-Za-z0-9-]+/[A-Za-z0-9_.-]+", row["repository"]))
        org, name = row["repository"].lower().split("/")
        require(org in orgs and name not in (".", ".."))
        agents = [row["agent"]] if "agent" in row else WORKERS
        require(all(agent in WORKERS for agent in agents))
        for agent in agents:
            group = groups.setdefault((org, agent), {})
            require(group.setdefault(name, row["id"]) == row["id"])
    scopes = {}
    active = {org for org, o in orgs.items() if digest(o["id"], "", 0) in demand}
    require(len(active) == len(demand))
    for org in sorted({org for org, _ in groups} | active):
        canonical = orgs[org]["login"]
        path = ROOT + "/installable_organizations/" + canonical + "/accessible_repositories"
        inventory = {}
        for repo in rows(api, path):
            owner, name = repo["full_name"].split("/")
            require(owner.lower() == org and name.lower() not in inventory)
            if repo.get("archived") or repo.get("disabled") or repo.get("has_issues") is False:
                continue
            inventory[name.lower()] = (name, repo["id"])
        if org in active:
            oid = orgs[org]["id"]
            fingerprints = demand[digest(oid, "", 0)]
            require(type(fingerprints) is list and fingerprints)
            wanted = {key: rid for key, (name, rid) in inventory.items()
                      if digest(oid, canonical + "/" + name, rid) in fingerprints}
            require(len(wanted) == len(fingerprints))
            groups.update({(org, agent): wanted for agent in WORKERS})
        for (owner, agent), wanted in groups.items():
            if owner != org:
                continue
            require(all(name in inventory and inventory[name][1] == rid for name, rid in wanted.items()))
            scopes[canonical, orgs[org]["id"], agent] = dict(inventory[name] for name in wanted)
    return scopes


def reconcile(api, apply):
    scopes = requested(api)
    print("verified requested worker scopes", len(scopes))
    for (org, oid, agent), products in scopes.items():
        installs = ROOT + "/organizations/" + org + "/installations"
        slug = agent + "-of-8i"
        app = api("GET", "/apps/" + slug, None)
        spec = CATALOG["apps"][slug]
        require(app["id"] == spec["id"] and app["owner"]["id"] == 334604670
                and app["permissions"] == spec["permissions"] and app["events"] == [])
        old = next((r for r in rows(api, installs) if r["app_slug"].split("/")[-1] == slug), None)
        if old:
            require(not old.get("suspended_at") and old["permissions"] == spec["permissions"]
                    and old.get("app_id", app["id"]) == app["id"]
                    and old.get("client_id", app["client_id"]) == app["client_id"]
                    and (old.get("client_id") == app["client_id"] or old.get("app_id") == app["id"]))
        if not apply:
            print(agent, "verify" if old else "join", len(products))
            continue
        if old and old.get("repository_selection") == "all":
            print(agent, "already covered by organization-wide grant")
            continue
        if old:
            endpoint = installs + "/" + str(old["id"]) + "/repositories"
            covered = {r["full_name"]: r["id"] for r in rows(api, endpoint)}
            if all(covered.get(org + "/" + name) == rid for name, rid in products.items()):
                print(agent, "already covered", len(products))
                continue
        rights = tuple((k,v) for k,v in spec["permissions"].items() if k not in ("metadata","issues"))
        grant = Grant(org, oid, slug, app["id"], app["client_id"], tuple(products),
                      "write", "re8ch", rights)
        receipt = transition(grant, "join", api)
        endpoint = installs + "/" + str(receipt["installation_id"]) + "/repositories"
        actual = {r["full_name"].split("/")[1]: r["id"] for r in rows(api, endpoint)}
        require(all(actual.get(k, v) == v for k,v in products.items()))
        desired = {**actual, **products}
        transition(replace(grant, repositories=tuple(desired)), "repositories", api,
                   receipt["installation_id"], previous=actual, desired=desired)
        print(agent, "verified", len(products))
