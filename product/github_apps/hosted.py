"""Hosted acceptance tasks. Bindings, signers and results never cross job boundaries."""
import base64
from dataclasses import replace
import json
import os
import re
import subprocess
import sys
import time

from .installer import CATALOG, Grant, github_api, require, transition


def assertion(pem, issuer):
    def encode(raw):
        return base64.urlsafe_b64encode(raw).rstrip(b"=")

    now = int(time.time())
    payload = json.dumps({"iat": now - 60, "exp": now + 240, "iss": issuer}).encode()
    message = encode(b'{"alg":"RS256","typ":"JWT"}') + b"." + encode(payload)
    # Linux hosted runner. Anonymous memory only, no PEM in argv or disk.
    fd = os.memfd_create("signer")
    try:
        os.write(fd, pem.encode())
        os.lseek(fd, 0, 0)
        result = subprocess.run(["openssl", "dgst", "-sha256", "-sign", f"/proc/self/fd/{fd}"],
                                pass_fds=(fd,), input=message, capture_output=True, env={"PATH": "/usr/bin:/bin"},
                                check=True, timeout=10)
        return (message + b"." + encode(result.stdout)).decode()
    finally:
        os.close(fd)


def issue_task(api, binding):
    owner, repo = binding["org"], binding["repo"]
    require(all(re.fullmatch(r"[a-zA-Z0-9_-][a-zA-Z0-9_.-]*", s) for s in (owner, repo)))
    path = f"/repos/{owner}/{repo}"
    meta = api("GET", path, None)
    require(meta["id"] == binding["repo_id"] and meta["owner"]["id"] == binding["org_id"])
    number = binding["number"]
    require(type(number) is int and number > 0)
    issue = api("GET", f"{path}/issues/{number}", None)
    require(issue["id"] == binding["issue_id"] and issue["number"] == number and "pull_request" not in issue)
    require(issue["state"] in ("open", "closed"))
    return {"task": "issue-state", "state": issue["state"]}


def bind_town(api, binding):
    """An additive grant for the installation owner's current repository only."""
    enterprise = binding["enterprise"]
    require(os.environ["GITHUB_REPOSITORY"] == "8iops/agent-gitops"
            and os.environ["GITHUB_REF"] == "refs/heads/main"
            and re.fullmatch(r"[A-Za-z0-9-]+", enterprise))
    org, repo = os.environ["GITHUB_REPOSITORY"].split("/")
    org_id, repo_id = int(os.environ["GITHUB_REPOSITORY_OWNER_ID"]), int(os.environ["GITHUB_REPOSITORY_ID"])
    root = f"/enterprises/{enterprise}/apps/organizations/{org}/installations"

    def rows(endpoint):
        for page in range(1, 101):
            batch = api("GET", f"{endpoint}?per_page=100&page={page}", None)
            require(isinstance(batch, list))
            for item in batch:
                yield item.get("value", item)
            if len(batch) < 100:
                return
        raise ValueError("incomplete listing")

    installs = list(rows(root))
    receipts = {}
    for slug in ("8i-courier", "8i-host", "8i-scout"):
        spec = CATALOG["apps"][slug]
        matches = [i for i in installs if i["app_slug"].split("/")[-1] == slug or i.get("app_id") == spec["id"]]
        require(len(matches) == 1)
        inst = matches[0]
        require(inst["app_slug"].split("/")[-1] == slug and inst["app_id"] == spec["id"]
                and inst["permissions"] == spec["permissions"] and not inst.get("suspended_at")
                and inst["repository_selection"] == "selected" and spec["benchmark"] is True)
        endpoint = f"{root}/{inst['id']}/repositories"
        before = {}
        for row in rows(endpoint):
            owner, name = row["full_name"].split("/")
            require(owner == org and name not in before)
            before[name] = row["id"]
        require(before.get(repo, repo_id) == repo_id)
        desired = dict(before, **{repo: repo_id})
        permissions = tuple((k, v) for k, v in spec["permissions"].items() if k not in ("issues", "metadata"))
        grant = Grant(org, org_id, slug, spec["id"], inst["client_id"], tuple(desired),
                      "write", enterprise, permissions)

        def bounded(method, path, data):
            require(method == "GET" or (binding.get("allowed_action") == "bind-town"
                                        and method == "PATCH" and path == endpoint + "/add"
                                        and data == {"repositories": [repo]}))
            return api(method, path, data)

        proof = transition(grant, "repositories", bounded, inst["id"], previous=before, desired=desired)
        require(proof["status"] == "verified" and repo in proof["repositories"])
        receipts[slug] = "selected" if repo in before else "added"
    return {"task": "bind-town", "roles": receipts}


def installation_task(api, binding, action):
    targets = binding["targets"]
    require(action in ("verify", "reconcile", "roundtrip") and targets)
    count = 0
    probed = False
    for target in targets:
        grant = Grant(**target["grant"])
        require(grant.enterprise == binding["enterprise"] and grant.enterprise)
        before = target["previous"]
        desired = target["desired"] if action == "reconcile" else before
        if action == "verify":
            require(set(grant.repositories) == set(before))
        require(grant.slug in CATALOG["apps"] and grant.slug != "8i-agent")
        def bounded(method, path, data):
            require(method == "GET" or (action in ("reconcile", "roundtrip") and method == "PATCH"))
            return api(method, path, data)
        receipt = transition(grant, "repositories", bounded, target["installation_id"],
                             previous=before, desired=desired)
        require(receipt["status"] == "verified")
        if action == "roundtrip" and target.get("probe"):
            name = target["probe"]
            require(len(before) > 1 and name in before and grant.slug == "8i-pulsar")
            reduced = {k: v for k, v in before.items() if k != name}
            try:
                transition(replace(grant, repositories=tuple(reduced)), "repositories",
                           bounded, target["installation_id"], previous=before, desired=reduced)
            finally:
                # Only restore the protected baseline. Reject concurrent scope changes.
                for attempt in range(3):
                    try:
                        transition(grant, "repositories", bounded, target["installation_id"],
                                   previous=reduced, desired=before)
                        break
                    except Exception:
                        if attempt == 2:
                            raise
                        time.sleep(2 ** attempt)
            probed = True
        count += 1
    require(action != "roundtrip" or probed)
    return {"task": action, "verified_installations": count}


def run(slug, binding, pem, action):
    require((slug == "8i-installer" or (slug in CATALOG["apps"] and slug != "8i-agent")) and binding["slug"] == slug)
    installer = slug == "8i-installer"
    app_id = binding["app_id"]
    installation = binding["installation_id"]
    require(all(type(i) is int and i > 0 for i in (app_id, installation)))
    if installer:
        # Existing selections need read access only. Every mutation below
        # still requires the exact action in the protected binding.
        require(action in ("verify", "bind-town") or binding.get("allowed_action") == action)
    if not installer:
        require(CATALOG["apps"][slug]["id"] == app_id)
    collaboration = action == "collaborate"
    if collaboration:
        from .collaboration import authorize, handoff
        mode = authorize(slug, binding)
    auth = github_api(assertion(pem, app_id))
    app = auth("GET", "/app", None)
    require(app["slug"] == slug and app["id"] == app_id)
    prefix = f"/app/installations/{installation}"
    inst = auth("GET", prefix, None)
    require(inst["app_id"] == app_id and inst["id"] == installation and inst["suspended_at"] is None)
    if installer:
        require(inst["target_type"] == "Enterprise" and inst["target_id"] > 0)
        require(inst["account"].get("slug", inst["account"].get("login")) == binding["enterprise"])
        scope = {}
    else:
        require(inst["target_type"] == "Organization" and inst["account"]["id"] == binding["org_id"])
        require(inst["account"]["login"] == binding["org"] and inst["repository_selection"] in ("selected", "all"))
        scope = {"repository_ids": [binding["repo_id"]], "permissions": {"issues": "write" if collaboration else "read"}}
        if collaboration:
            scope["permissions"].update({"pull_requests": "read", "actions": "read"})
    access = auth("POST", prefix + "/access_tokens", scope)
    require(access["token"])
    api = github_api(access["token"])
    try:
        if installer:
            result = (bind_town(api, binding) if action == "bind-town"
                      else installation_task(api, binding, action))
        else:
            require(access["permissions"]["issues"] == ("write" if collaboration else "read"))
            result = handoff(api, slug, mode) if collaboration else issue_task(api, binding)
    finally:
        api("DELETE", "/installation/token", None)
    return dict(result, actor=slug + "[bot]", authenticated=True, revoked=True)


def main():
    slug = os.environ["APP_IDENTITY"]
    pem = os.environ.pop("APP_SIGNING_PEM", "")
    config = os.environ.pop("APP_BINDING", "")
    if not pem or not config:
        sys.exit("Hosted signing or private binding unavailable")
    try:
        receipt = run(slug, json.loads(config), pem, os.environ["REQUESTED_ACTION"])
    except Exception as error:
        frames = []
        trace = error.__traceback__
        while trace:
            if trace.tb_frame.f_code.co_filename.endswith(("hosted.py", "installer.py")):
                frames.append(str(trace.tb_lineno))
            trace = trace.tb_next
        sys.exit("Hosted verification failed: " + type(error).__name__ + " steps " + "/".join(frames))
    print(json.dumps(receipt, sort_keys=True))


if __name__ == "__main__":
    main()
