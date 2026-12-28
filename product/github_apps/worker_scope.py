"""Reconcile only the authorized product repositories served by the 8i workers."""
from dataclasses import replace
from .fleet_scope import ROOT, rows
from .installer import CATALOG, Grant, require, transition

AGENTS = "zenith solaris aurora eclipse magnetar nebula pulsar quasar redshift supernova".split()
ORG = 283958313
MOBILE = 1482162258
PRODUCTS = {1386797500, 1427102412, 1461281689, MOBILE}
INSTALLS = ROOT + "/organizations/re8ch/installations"


def reconcile(api, apply):
    available = ROOT + "/installable_organizations/re8ch/accessible_repositories"
    available_products = {r["full_name"].split("/")[1]: r["id"] for r in rows(api, available)
                if r["id"] in PRODUCTS and r["full_name"].split("/")[0].lower() == "re8ch"}
    require(set(available_products.values()) == PRODUCTS and len(available_products) == len(PRODUCTS))
    installed = {r["app_slug"].split("/")[-1]: r for r in rows(api, INSTALLS)}
    for agent in AGENTS:
        products = {name: rid for name, rid in available_products.items()
                    if rid != MOBILE or agent in ("zenith", "solaris")}
        slug = agent + "-of-8i"
        app = api("GET", "/apps/" + slug, None)
        spec = CATALOG["apps"][slug]
        require(app["id"] == spec["id"] and app["owner"]["id"] == 334604670
                and app["permissions"] == spec["permissions"] and app["events"] == [])
        old = installed.get(slug)
        if old and old["permissions"] != spec["permissions"]:
            print(agent, "installation needs permission review")
            continue
        if not apply:
            print(agent, "verify" if old else "join")
            continue
        rights = tuple((k,v) for k,v in spec["permissions"].items() if k not in ("metadata","issues"))
        grant = Grant("re8ch", ORG, slug, app["id"], app["client_id"], tuple(products),
                      "write", "re8ch", rights)
        receipt = transition(grant, "join", api)
        endpoint = INSTALLS + "/" + str(receipt["installation_id"]) + "/repositories"
        actual = {r["full_name"].split("/")[1]: r["id"] for r in rows(api, endpoint)}
        require(all(actual.get(k, v) == v for k,v in products.items()))
        transition(replace(grant, repositories=tuple({**actual, **products})), "repositories", api, receipt["installation_id"],
                   previous=actual, desired={**actual, **products})
        print(agent, "verified", len(products))
