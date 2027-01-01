"""Trusted 8i worker adapter. Bindings come from authorized private state only."""
from dataclasses import dataclass
from http.client import HTTPException
import re
import json
import time
from urllib.request import build_opener, HTTPRedirectHandler, Request
from urllib.error import HTTPError

from product.github_apps.inspect_consumer import CATALOG, public_slug


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


RETRY_SECONDS = (1, 3)


def repeatable(method, path):
    """Reads and installation tokens. Repeating any other write could apply it twice."""
    return (method == "GET" or (method == "DELETE" and path == "/installation/token")
            or (method == "POST" and re.fullmatch(r"/app/installations/[0-9]+/access_tokens", path) is not None))


def github_api(token):
    """Use a short-lived enterprise installation token only inside the worker."""
    opener = build_opener(NoRedirect())

    def call(method, path, body):
        request = Request("https://api.github.com" + path, method=method,
                          data=json.dumps(body).encode() if body is not None else None,
                          headers={"Accept": "application/vnd.github+json",
                                   "Authorization": "Bearer " + token,
                                   "Content-Type": "application/json",
                                   "X-GitHub-Api-Version": "2026-03-10"})
        for delay in (*(RETRY_SECONDS if repeatable(method, path) else ()), None):
            try:
                with opener.open(request, timeout=20) as response:
                    return json.load(response) if response.status != 204 else None
            except HTTPError as error:
                raise RuntimeError(f"GitHub {method} failed ({error.code})") from None
            except (OSError, HTTPException):
                # No answer arrived. The link to GitHub drops single connections.
                if delay is None:
                    raise
                time.sleep(delay)

    return call


@dataclass(frozen=True)
class Grant:
    org: str
    org_id: int
    slug: str
    app_id: int
    client_id: str
    repositories: tuple[str, ...]
    issues: str
    enterprise: str | None = None
    approved_permissions: tuple[tuple[str, str], ...] = ()

    def __post_init__(self):
        object.__setattr__(self, "slug", public_slug(self.slug))


def require(ok):
    if not ok:
        raise ValueError("unverified installation scope")


def transition(g: Grant, action: str, api=None, installation_id=None, *, previous=None, desired=None):
    """api(method, path, body) must raise on failure and use an installer token."""
    require(action in ("join", "leave", "repositories"))
    require(all(re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9-]*", s)
                for s in (g.org, g.slug, g.enterprise or "standalone")))
    require(g.app_id > 0 and g.org_id > 0 and g.client_id and g.issues in ("read", "write"))
    require(g.repositories and all(re.fullmatch(r"[\w.-]+", r, re.ASCII)
                                   and r not in (".", "..") for r in g.repositories))
    spec = CATALOG["apps"].get(g.slug)
    require(spec and spec["id"] == g.app_id and g.slug != "8i-agent")
    permissions = {"metadata": "read", "issues": g.issues}
    if g.approved_permissions:
        from .capabilities import blueprint
        allowed = blueprint()["agent"]
        for key, level in g.approved_permissions:
            require(key in allowed and key not in permissions and level in ("read", "write"))
            require(allowed[key] in (level, "write") and spec["permissions"].get(key) in (level, "write"))
            permissions[key] = level
    if action != "join":
        require(type(installation_id) is int and installation_id > 0)
    if g.enterprise is None:
        url = (f"https://github.com/apps/{g.slug}/installations/new" if action == "join"
               else f"https://github.com/organizations/{g.org}/settings/installations/{installation_id}")
        return {"status": "owner_action_required", "url": url}

    root = f"/enterprises/{g.enterprise}/apps"
    path = f"{root}/organizations/{g.org}/installations"

    def rows(endpoint):
        for page in range(1, 101):
            batch = api("GET", f"{endpoint}?per_page=100&page={page}", None)
            require(isinstance(batch, list))
            for item in batch:
                yield item.get("value", item)
            if len(batch) < 100:
                return
        raise ValueError("incomplete listing")

    def current():
        matches = []
        for row in rows(path):
            slug = row["app_slug"].split("/")[-1]
            if slug == g.slug or row.get("app_id") == g.app_id:
                require(slug == g.slug and row.get("app_id", g.app_id) == g.app_id)
                require(row.get("client_id", g.client_id) == g.client_id)
                matches.append(row)
        require(len(matches) <= 1)
        return matches[0] if matches else None

    require(any(o["id"] == g.org_id and o["login"].lower() == g.org.lower()
                for o in rows(root + "/installable_organizations")))
    old = current()
    if action == "leave":
        if old:
            require(old["id"] == installation_id)
            api("DELETE", f"{path}/{installation_id}", None)
            require(current() is None)
        return {"status": "absent"}

    if action == "repositories":
        require(old and old["id"] == installation_id and old["repository_selection"] == "selected"
                and not old.get("suspended_at") and old["permissions"] == permissions)
        require(old.get("client_id") == g.client_id or old.get("app_id") == g.app_id)
        require(isinstance(previous, dict) and isinstance(desired, dict) and desired)
        require(set(desired) == set(g.repositories))
        for mapping in (previous, desired):
            require(all(type(i) is int and i > 0 for i in mapping.values()))
            require(len(set(mapping.values())) == len(mapping))
            require(all(re.fullmatch(r"[A-Za-z0-9_.-]+", k) and k not in (".", "..") for k in mapping))
            require(len({k.lower() for k in mapping}) == len(mapping))
        endpoint = f"{path}/{installation_id}/repositories"

        def repository_map(endpoint):
            result = {}
            for row in rows(endpoint):
                owner, name = row["full_name"].split("/")
                require(owner.lower() == g.org.lower() and name not in result)
                result[name] = row["id"]
            return result

        actual = repository_map(endpoint)
        if actual != desired:
            require(actual == previous)
            available = repository_map(f"{root}/installable_organizations/{g.org}/accessible_repositories")
            require(all(available.get(k) == v for k, v in desired.items()))
            require(all(previous[k] == desired[k] for k in previous.keys() & desired.keys()))
            # Reduce first. A failed update never silently widens the old grant.
            expected = dict(previous)
            for verb, names in (("remove", previous.keys() - desired.keys()),
                                ("add", desired.keys() - previous.keys())):
                if names:
                    api("PATCH", endpoint + "/" + verb, {"repositories": sorted(names)})
                    for name in names:
                        if verb == "remove":
                            expected.pop(name)
                        else:
                            expected[name] = desired[name]
                    require(repository_map(endpoint) == expected)
        after = current()
        require(after and after["id"] == installation_id and after["repository_selection"] == "selected"
                and not after.get("suspended_at") and after["permissions"] == permissions)
        return {"status": "verified", "installation_id": installation_id, "repositories": sorted(desired)}

    if not old:
        app = api("GET", "/apps/" + g.slug, None)
        require(app["id"] == g.app_id and app["client_id"] == g.client_id
                and app["owner"]["login"] == "8iops" and app["permissions"] == permissions
                and app["events"] == [])
        created = api("POST", path, {"client_id": g.client_id, "repository_selection": "selected",
                                    "repositories": list(g.repositories)})
        require(created["app_id"] == g.app_id and created["account"]["id"] == g.org_id)
        old = current()
        require(old and old["id"] == created["id"])
    # Never POST an existing installation: GitHub may accept pending upgrades.
    require(old["repository_selection"] == "selected" and old["permissions"] == permissions
            and not old.get("suspended_at"))
    return {"status": "installed", "installation_id": old["id"], "repository_readback": "required"}
