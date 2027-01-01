"""Loopback-only installation broker for an isolated Centurion pod."""
import base64
import json
import os
import re
import threading
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from .hosted import assertion
from .inspect_consumer import public_slug
from .installer import CATALOG, github_api, require


def pages(api, endpoint, key=None, *, verify_count=False):
    page = 1
    expected = None
    while True:
        data = api("GET", f"{endpoint}?per_page=100&page={page}", None)
        rows = data[key] if key else data
        if verify_count:
            if page == 1:
                expected = data.get("total_count")
            if data.get("total_count") != expected:
                raise RuntimeError("repository count changed during discovery")
            if expected is not None and len(rows) != min(100, expected - (page - 1) * 100):
                raise RuntimeError("incomplete repository page")
        yield from rows
        if len(rows) < 100:
            return
        page += 1


# Concurrent loopback callers share the same limit on live discovery credentials.
_LIST_WORKERS = 3
_list_slots = threading.BoundedSemaphore(_LIST_WORKERS)


_DISCOVERY = "8i-agent"


def writer_slug(agent_ref):
    require(isinstance(agent_ref, str) and re.fullmatch(r"centurion-[a-z]+", agent_ref))
    slug = public_slug(agent_ref.replace("centurion-", "8i-", 1))
    require(slug.endswith("-of-8i") and slug in CATALOG["apps"])
    return slug


def _installations(auth, orgs, slug=_DISCOVERY):
    app = CATALOG["apps"][slug]["id"]
    for install in pages(auth, "/app/installations"):
        owner = install["account"]
        if (install["app_id"] != app or install["suspended_at"] is not None
                or owner["type"] != "Organization" or owner["id"] not in orgs):
            continue
        yield install


# A writer App can be installed on an entire organization. One page of
# installation metadata maps to one GraphQL query, not one token per repository.
_DISPATCH = """query($ids:[ID!]!) {nodes(ids:$ids) {
 ... on Repository {id databaseId nameWithOwner
 object(expression:"HEAD:.github/workflows/owner-dispatch.yml") { ... on Blob {oid text isTruncated isBinary} }}
}}"""


def _writer_registration(api, repositories):
    from owner_edits import REPO
    from owner_wake import workflow_pin
    for start in range(0, len(repositories), 100):
        batch = repositories[start:start+100]
        ids = [r["node_id"] for r in batch]
        require(all(isinstance(i, str) and i for i in ids) and len(ids) == len(set(ids)))
        data = api("POST", "/graphql", {"query": _DISPATCH, "variables": {"ids": ids}})
        nodes = data["data"]["nodes"]
        require(not data.get("errors") and len(nodes) == len(batch))
        for repo, node in zip(batch, nodes):
            name, rid = repo["full_name"], repo["id"]
            require(node["id"] == repo["node_id"] and node["databaseId"] == rid
                    and node["nameWithOwner"] == name)
            # Return only canonical identities and registration state. No file
            # contents, private installation credentials or general App rights.
            row = dict(repository=name, scope=f"{name.split('/')[0].lower()}/id-{rid}")
            if name.lower() != REPO:
                blob = node["object"]
                if not blob:
                    yield dict(row, reason="missing")
                    continue
                try:
                    # Keep the blob local to the broker. The same verifier checks
                    # repository guard, template digest and raw Git blob identity.
                    # Delivery still re-reads the current workflow independently.
                    if blob["isTruncated"] or blob["text"] is None:
                        yield dict(row, reason="unavailable")
                        continue
                    require(blob["isTruncated"] is False and blob["isBinary"] is False
                            and isinstance(blob["text"], str))
                    contents = dict(sha=blob["oid"],
                                    content=base64.b64encode(blob["text"].encode()).decode("ascii"))
                    workflow_pin(name, rid, lambda _: contents)
                except (ValueError, KeyError, TypeError, AttributeError):
                    yield dict(row, reason="unverified")
                    continue
                except (RuntimeError, OSError):
                    yield dict(row, reason="unavailable")
                    continue
            yield dict(row, permissions={"issues": "write"})


def _discover(auth, orgs, slug=_DISCOVERY):
    if not orgs:
        return [] if slug == _DISCOVERY else dict(approved=[], missing=[])
    installs = list(_installations(auth, orgs, slug))
    owners = {install["account"]["id"] for install in installs}
    if (slug == _DISCOVERY and owners != set(orgs)) or len(installs) != len(owners):
        raise RuntimeError("incomplete organization coverage")

    def repositories(install):
        with _list_slots:
            path = f"/app/installations/{install['id']}/access_tokens"
            permissions = {"metadata": "read"}
            if slug != _DISCOVERY:
                if (install["permissions"].get("issues") != "write" or
                        install["permissions"].get("contents") not in ("read", "write")):
                    return []
                permissions["contents"] = "read"
            metadata = auth("POST", path, {"permissions": permissions})
            api = github_api(metadata["token"])
            try:
                rows = []
                for repo in pages(api, "/installation/repositories", "repositories", verify_count=True):
                    require(repo["owner"]["id"] == install["account"]["id"])
                    if slug == _DISCOVERY:
                        rows.append(dict(repository=repo["full_name"], permissions=install["permissions"]))
                        continue
                    if (repo.get("archived") or repo.get("disabled") or repo.get("fork")
                            or repo.get("has_issues") is False):
                        continue
                    owner = install["account"]["login"].lower()
                    require(repo["full_name"].split("/")[0].lower() == owner
                            and type(repo["id"]) is int and repo["id"] > 0)
                    rows.append(repo)
                return rows if slug == _DISCOVERY else list(_writer_registration(api, rows))
            finally:
                api("DELETE", "/installation/token", None)

    # Do not stream a partial inventory if a worker or its revocation fails.
    with ThreadPoolExecutor(max_workers=_LIST_WORKERS) as pool:
        rows = [row for group in pool.map(repositories, installs) for row in group]
    if len({row["repository"].casefold() for row in rows}) != len(rows):
        raise RuntimeError("duplicate repository during discovery")
    rows.sort(key=lambda row: row["repository"].casefold())
    if slug != _DISCOVERY:
        require(len({row["scope"] for row in rows}) == len(rows))
        return dict(approved=[r for r in rows if "permissions" in r],
                    missing=[r for r in rows if "reason" in r])
    return rows


def writer_api(agent_ref, agent_pem):
    require(agent_pem)
    slug = writer_slug(agent_ref)
    return slug, github_api(assertion(agent_pem, CATALOG["apps"][slug]["id"]))


@contextmanager
def draft_client(agent_ref, agent_pem, orgs, target):
    # Server-side only. Never serialize this client or its credential to loopback callers.
    require(re.fullmatch(r"[a-z0-9-]+/id-[1-9][0-9]{0,18}", target))
    slug, auth = writer_api(agent_ref, agent_pem)
    scoped = resolve(auth, orgs, target, True, slug=slug, draft=True)
    api = github_api(scoped["token"])
    try:
        yield slug, api, scoped["repository"]
    finally:
        api("DELETE", "/installation/token", None)


def resolve(auth, orgs, target, write=False, *, slug=_DISCOVERY, draft=False):
    require(not write or slug != _DISCOVERY)
    if not target:
        require(not write and slug == _DISCOVERY)
        return _discover(auth, orgs)
    require(re.fullmatch(r"[a-zA-Z0-9-]+/[a-zA-Z0-9_.-]+", target))
    for install in _installations(auth, orgs, slug):
        owner = install["account"]
        if target.split("/")[0].lower() != owner["login"].lower():
            continue
        path = f"/app/installations/{install['id']}/access_tokens"
        permissions = install["permissions"]
        metadata = auth("POST", path, {"permissions": {"metadata": "read"}})
        api = github_api(metadata["token"])
        try:
            for repo in pages(api, "/installation/repositories", "repositories"):
                require(repo["owner"]["id"] == owner["id"])
                alias = bool(re.fullmatch(r"[a-z0-9-]+/id-[1-9][0-9]{0,18}", target))
                if alias:
                    if target != f"{owner['login'].lower()}/id-{repo['id']}":
                        continue
                    require(repo["full_name"].split("/")[0].lower() == owner["login"].lower())
                if alias or target.lower() == repo["full_name"].lower():
                    if write:
                        require(not repo.get("archived") and not repo.get("disabled"))
                    # Workers comment on Issues and talk in Discussions. Only the internal draft publisher can obtain PR write access.
                    allowed = {k: "write" if write and v == "write" and k in ("issues", "discussions") else "read"
                               for k, v in permissions.items() if v in ("read", "write")
                               and k in ("contents", "issues", "pull_requests", "actions", "discussions")}
                    if draft:
                        require(write and slug != _DISCOVERY and permissions.get("pull_requests") == "write")
                        allowed = dict(actions="read", contents="read", issues="read", pull_requests="write")
                        require(all(permissions.get(k) in ("read", "write") for k in allowed))
                    require(allowed and (not write or draft or allowed.get("issues") == "write"))
                    scoped = auth("POST", path, {"repository_ids": [repo["id"]], "permissions": allowed})
                    result = {"token": scoped["token"]}
                    if alias:
                        result["repository"] = repo["full_name"]
                        if repo.get("default_branch"):
                            result["default_branch"] = repo["default_branch"]
                    if write:
                        result["actor"] = slug + "[bot]"
                    return result
        finally:
            api("DELETE", "/installation/token", None)
    raise PermissionError()


def start(writable=lambda: True):
    pem = os.environ.pop("GITHUB_APP_SIGNING_PEM", "")
    agent_pem = os.environ.pop("GITHUB_AGENT_SIGNING_PEM", "")
    agent_ref = os.getenv("AGENT_TOWN_AGENT_REF")
    ids = os.getenv("GITHUB_APP_ORG_IDS", "")
    if not pem or not re.fullmatch(r"[1-9]\d*(,[1-9]\d*)*", ids):
        return
    orgs = set(map(int, ids.split(",")))

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def do_POST(self):
            if (self.headers.get("Host") != "127.0.0.1:8768" or self.headers.get("Origin")
                    or self.headers.get("X-Centurion") != "github" or self.path not in ("/", "/draft", "/writer-scopes")):
                self.send_error(403)
                return
            try:
                size = int(self.headers["Content-Length"])
                require(0 < size < 512)
                request = json.loads(self.rfile.read(size))
                require(isinstance(request, dict) and isinstance(request.get("repository"), str))
                target = request["repository"]
                if self.path == "/writer-scopes":
                    require(writable() and request == {"repository": ""})
                    slug, auth = writer_api(agent_ref, agent_pem)
                    value = _discover(auth, orgs, slug)
                elif self.path == "/draft":
                    require(writable() and set(request) == {"repository", "issue"}
                            and type(request["issue"]) is int and 0 < request["issue"] < 2**31)
                    with draft_client(agent_ref, agent_pem, orgs, target) as (slug, api, repository):
                        from product.github_apps.named_draft import publish
                        value = publish(slug, api, repository, target, request["issue"])
                else:
                    write = request.get("write", False)
                    require(set(request) <= {"repository", "write"} and type(write) is bool)
                    require(not write or writable())
                    if write:
                        slug, auth = writer_api(agent_ref, agent_pem)
                    else:
                        slug = _DISCOVERY
                        auth = github_api(assertion(pem, CATALOG["apps"][slug]["id"]))
                    value = resolve(auth, orgs, target, write, slug=slug)
            except (ValueError, PermissionError):
                self.send_error(403)
                return
            except Exception:
                self.send_error(502)
                return
            self.send_response(200)
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(json.dumps(value).encode())

    server = ThreadingHTTPServer(("127.0.0.1", 8768), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
