"""Read GitHub installation metadata without persisting customer data."""
import argparse
import json
import re
import subprocess
from pathlib import Path


CATALOG = json.loads(Path(__file__).with_name("catalog.json").read_text())


# GitHub Environments and private bindings retain their original keys.
ENVIRONMENTS = {slug: "8i-" + slug.removesuffix("-of-8i")
                for slug in CATALOG["apps"] if slug.endswith("-of-8i")}
SLUGS = {env: slug for slug, env in ENVIRONMENTS.items()}


def public_slug(identity):
    return SLUGS.get(identity, identity)


def github(path):
    return json.loads(subprocess.check_output(["gh", "api", "--hostname", "github.com", path]))


def inspect(org, slug, read=github):
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9-]{0,38}", org):
        raise ValueError("Invalid organization")
    spec = CATALOG["apps"][slug]
    app = read(f"apps/{slug}")
    if (app["owner"]["login"] != CATALOG["app_owner"] or app["id"] != spec["id"]
            or app["permissions"] != spec["permissions"]
            or sorted(app["events"]) != sorted(spec["events"])):
        raise ValueError("Vendor registration differs from catalog")
    allowed = [spec["permissions"], *spec.get("legacy_permissions", [])]
    if "read_only_overrides" in spec:
        allowed.append({**spec["permissions"], **spec["read_only_overrides"]})
    result = {"app_owner": CATALOG["app_owner"],
              "product_repository": CATALOG["product_repository"],
              "app": slug, "consumer": org,
              "install": f"https://github.com/apps/{slug}/installations/new"}
    page = 1
    while True:
        data = read(f"orgs/{org}/installations?per_page=100&page={page}")
        for item in data["installations"]:
            if item["app_id"] != spec["id"]:
                continue
            account = item["account"]
            if (item["target_type"] != "Organization" or account["login"].lower() != org.lower()
                    or item["app_slug"] != slug):
                raise ValueError("Consumer identity mismatch")
            if item["suspended_at"]:
                state = "suspended"
            elif (item["repository_selection"] != "selected"
                  or item["permissions"] not in allowed
                  or sorted(item["events"]) != sorted(spec["events"])):
                state = "scope-drift"
            else:
                state = "installed"
            return dict(result, state=state, organization_id=account["id"],
                        issues=item["permissions"].get("issues", "none"),
                        current_profile=item["permissions"] == spec["permissions"],
                        installation_id=item["id"], selection=item["repository_selection"])
        if page * 100 >= data["total_count"]:
            return dict(result, state="not-installed")
        page += 1


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("organization")
    parser.add_argument("--app", choices=CATALOG["apps"], default="8i-agent")
    args = parser.parse_args()
    report = inspect(args.organization, args.app)
    print(json.dumps(report))
    raise SystemExit(0 if report["state"] == "installed" else 1)
