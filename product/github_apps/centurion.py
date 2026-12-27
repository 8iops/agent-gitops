"""Loopback-only installation broker for an isolated Centurion pod."""
import json
import os
import re
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from .hosted import assertion
from .installer import CATALOG, github_api, require


def pages(api, endpoint, key=None):
    page = 1
    while True:
        data = api("GET", f"{endpoint}?per_page=100&page={page}", None)
        rows = data[key] if key else data
        yield from rows
        if len(rows) < 100:
            return
        page += 1


def resolve(auth, orgs, target, write=False):
    app = CATALOG["apps"]["8i-agent"]["id"]
    if target:
        require(re.fullmatch(r"[a-zA-Z0-9-]+/[a-zA-Z0-9_.-]+", target))
    result = []
    for install in pages(auth, "/app/installations"):
        owner = install["account"]
        if (install["app_id"] != app or install["suspended_at"] is not None
                or owner["type"] != "Organization" or owner["id"] not in orgs):
            continue
        if target and target.split("/")[0].lower() != owner["login"].lower():
            continue
        path = f"/app/installations/{install['id']}/access_tokens"
        permissions = install["permissions"]
        metadata = auth("POST", path, {"permissions": {"metadata": "read"}})
        api = github_api(metadata["token"])
        try:
            for repo in pages(api, "/installation/repositories", "repositories"):
                require(repo["owner"]["id"] == owner["id"])
                if not target:
                    result.append(dict(repository=repo["full_name"], permissions=permissions))
                elif (target.lower() == repo["full_name"].lower() or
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
    if target:
        raise PermissionError()
    return result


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
