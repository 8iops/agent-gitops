"""Discover demand with the read App. Only opaque digests cross into the installer job."""
import hashlib
import json
import os
import re

from .owner_links import branch_param
from .centurion import _installations, pages
from .hosted import assertion
from .installer import CATALOG, github_api, require


def digest(oid, slug, rid):
    return hashlib.sha256(f"{oid}:{slug.lower()}:{rid}".encode()).hexdigest()


def eligible(api, repo, pin):
    if (repo.get("archived") or repo.get("disabled") or repo.get("fork")
            or repo.get("has_issues") is False
            or not repo.get("open_issues_count")):
        return False
    slug = repo["full_name"]
    require(re.fullmatch(r"[A-Za-z0-9-]+/[A-Za-z0-9_.-]+", slug))
    root = "/repos/" + slug

    def get(path):
        return api("GET", root + path, None)

    try:
        pin(slug, repo["id"], get, repo["default_branch"])
        if not get("/branches/" + branch_param(repo["default_branch"]))["protected"]:
            return False
    except RuntimeError as exc:
        if str(exc) == "GitHub GET failed (404)":
            return False
        raise
    except ValueError:
        return False
    # GitHub's open_issues_count includes PRs.
    return any("pull_request" not in item and not item.get("locked")
               for item in pages(api, root + "/issues"))


def discover(auth, orgs, pin):
    result = {}
    for install in _installations(auth, orgs):
        oid = install["account"]["id"]
        path = f"/app/installations/{install['id']}/access_tokens"
        lease = auth("POST", path, {"permissions": {"contents": "read", "issues": "read"}})
        api = github_api(lease["token"])
        try:
            for repo in pages(api, "/installation/repositories", "repositories", verify_count=True):
                require(repo["owner"]["id"] == oid)
                if eligible(api, repo, pin):
                    result.setdefault(digest(oid, "", 0), []).append(digest(oid, repo["full_name"], repo["id"]))
        finally:
            api("DELETE", "/installation/token", None)
    return result


def main():
    from owner_wake import workflow_pin
    require(os.environ["GITHUB_REPOSITORY"] == "8iops/agent-gitops" and os.environ["GITHUB_REF"] == "refs/heads/main")
    orgs = set(map(int, os.environ["APP_ORG_IDS"].split(",")))
    pem = os.environ.pop("APP_SIGNING_PEM")
    app = CATALOG["apps"]["8i-agent"]["id"]
    # Refresh the short-lived assertion on every exchange during long scans.
    def auth(*args):
        return github_api(assertion(pem, app))(*args)
    result = discover(auth, orgs, workflow_pin)
    print("verified active product workflows", sum(map(len, result.values())))
    with open(os.environ["GITHUB_OUTPUT"], "a") as out:
        print("demand=" + json.dumps(result, separators=(",", ":")), file=out)


if __name__ == "__main__":
    main()
