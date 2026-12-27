"""Loopback-only installation broker for an isolated Centurion pod."""
import json
import os
import re
import threading
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from .hosted import assertion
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


def _installations(auth, orgs):
    app = CATALOG["apps"]["8i-agent"]["id"]
    for install in pages(auth, "/app/installations"):
        owner = install["account"]
        if (install["app_id"] != app or install["suspended_at"] is not None
                or owner["type"] != "Organization" or owner["id"] not in orgs):
            continue
        yield install


def _discover(auth, orgs):
    if not orgs:
        return []
    installs = list(_installations(auth, orgs))
    owners = {install["account"]["id"] for install in installs}
    if owners != set(orgs) or len(installs) != len(owners):
        raise RuntimeError("incomplete organization coverage")

    def repositories(install):
        with _list_slots:
            path = f"/app/installations/{install['id']}/access_tokens"
            metadata = auth("POST", path, {"permissions": {"metadata": "read"}})
            api = github_api(metadata["token"])
            try:
                rows = []
                for repo in pages(api, "/installation/repositories", "repositories", verify_count=True):
                    require(repo["owner"]["id"] == install["account"]["id"])
                    rows.append(dict(repository=repo["full_name"], permissions=install["permissions"]))
                return rows
            finally:
                api("DELETE", "/installation/token", None)

    # Do not stream a partial inventory if a worker or its revocation fails.
    with ThreadPoolExecutor(max_workers=_LIST_WORKERS) as pool:
        rows = [row for group in pool.map(repositories, installs) for row in group]
    if len({row["repository"].casefold() for row in rows}) != len(rows):
        raise RuntimeError("duplicate repository during discovery")
    return sorted(rows, key=lambda row: row["repository"].casefold())


def resolve(auth, orgs, target, write=False):
    if not target:
        return _discover(auth, orgs)
    require(re.fullmatch(r"[a-zA-Z0-9-]+/[a-zA-Z0-9_.-]+", target))
    for install in _installations(auth, orgs):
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
                if (target.lower() == repo["full_name"].lower() or
                        target == f"re8ch/id-{repo['id']}" and owner["login"].lower() == "re8ch"):
                    allowed = {k: "write" if write and v == "write" and k != "actions" else "read"
                               for k, v in permissions.items() if v in ("read", "write")
                               and k in ("contents", "issues", "pull_requests", "actions", "discussions")}
                    require(allowed and (not write or "write" in allowed.values()))
                    scoped = auth("POST", path, {"repository_ids": [repo["id"]], "permissions": allowed})
                    if target.startswith("re8ch/id-"):
                        require(target == f"re8ch/id-{repo['id']}")
                        return {"token": scoped["token"], "repository": repo["full_name"]}
                    return {"token": scoped["token"]}
        finally:
            api("DELETE", "/installation/token", None)
    raise PermissionError()


def start(writable=lambda: True):
    pem = os.environ.pop("GITHUB_APP_SIGNING_PEM", "")
    ids = os.getenv("GITHUB_APP_ORG_IDS", "")
    if not pem or not re.fullmatch(r"[1-9]\d*(,[1-9]\d*)*", ids):
        return
    orgs = set(map(int, ids.split(",")))

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def do_POST(self):
            if (self.headers.get("Host") != "127.0.0.1:8768" or self.headers.get("Origin")
                    or self.headers.get("X-Centurion") != "github" or self.path != "/"):
                self.send_error(403)
                return
            try:
                size = int(self.headers["Content-Length"])
                require(0 < size < 512)
                request = json.loads(self.rfile.read(size))
                write = request.get("write") is True
                require(not write or writable())
                app = CATALOG["apps"]["8i-agent"]["id"]
                auth = github_api(assertion(pem, app))
                value = resolve(auth, orgs, request["repository"], write)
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
