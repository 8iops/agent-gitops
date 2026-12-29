"""Explicitly reconcile named worker Apps across RE8CH, preserving registered permissions."""
from collections import Counter
import re
import time

from .fleet_scope import ROOT, rows
from .installer import CATALOG, require
from .owner_identity import APP_IDS


def organizations(api):
    result = {}
    names = set()
    for row in rows(api, ROOT + "/installable_organizations"):
        oid, login = row["id"], row["login"]
        require(type(oid) is int and oid > 0 and oid not in result
                and re.fullmatch("[a-zA-Z0-9-]+", login) and login.lower() not in names)
        names.add(login.lower())
        result[oid] = ROOT + "/organizations/" + login + "/installations"
    require(result and 334604670 in result)
    return result


def applications(api):
    result = {}
    for agent, aid in APP_IDS.items():
        slug = agent + "-of-8i"
        spec = CATALOG["apps"][slug]
        app = api("GET", "/apps/" + slug, None)
        require(app["id"] == aid == spec["id"] and app["slug"] == slug
                and app["owner"]["id"] == 334604670 and app["events"] == []
                and app["permissions"] == spec["permissions"] and app["client_id"])
        result[slug] = (aid, app["client_id"])
    require(len({cid for _, cid in result.values()}) == len(result))
    return result


def inventory(api, path, apps):
    result = {}
    for row in rows(api, path):
        slug = row["app_slug"].split("/")[-1]
        if slug not in apps:
            require(all(row.get("app_id") != aid and row.get("client_id") != cid for aid, cid in apps.values()))
            continue
        aid, cid = apps[slug]
        require(slug not in result and type(row["id"]) is int and row["id"] > 0
                and row.get("app_id", aid) == aid and row.get("client_id", cid) == cid
                and (row.get("app_id") == aid or row.get("client_id") == cid)
                and not row.get("suspended_at") and not row.get("events")
                and row["permissions"] == CATALOG["apps"][slug]["permissions"]
                and row["repository_selection"] in ("all", "selected"))
        result[slug] = (row["id"], row["repository_selection"])
    return result


def reconcile(api, apply):
    orgs, apps = organizations(api), applications(api)
    plan = {oid: inventory(api, path, apps) for oid, path in orgs.items()}
    counts = Counter(group.get(slug, (None, "missing"))[1] for group in plan.values() for slug in apps)
    print("enterprise organizations", len(orgs), "workers", len(apps),
          "all", counts["all"], "selected", counts["selected"], "missing", counts["missing"], flush=True)
    if not apply:
        return
    require(organizations(api) == orgs)
    for index, (oid, path) in enumerate(orgs.items(), 1):
        expected = plan[oid]
        require(inventory(api, path, apps) == expected)
        for slug, (aid, cid) in apps.items():
            if slug in expected:
                iid, selection = expected[slug]
                if selection == "all":
                    continue
                api("PATCH", f"{path}/{iid}/repositories", {"repository_selection": "all"})
            else:
                created = api("POST", path, {"client_id": cid, "repository_selection": "all"})
                require(created["account"]["id"] == oid and created["app_id"] == aid)
                iid = created["id"]
            expected[slug] = (iid, "all")
            # Serialize mutations. A retry always starts from fresh installation state.
            time.sleep(1)
        require(inventory(api, path, apps) == expected)
        print("organization verified", index, "workers", len(expected), flush=True)
    require(organizations(api) == orgs and applications(api) == apps)
    for oid, path in orgs.items():
        require(inventory(api, path, apps) == plan[oid])
    print("verified enterprise installations", len(orgs) * len(apps), flush=True)
