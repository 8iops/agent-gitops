"""GitHub App comments on existing authorized issue and PR conversations."""
import re

import owner_edits as edits
from product.github_apps import owner_identity as identity

_IDS = {
    edits.REPO: 1435935941,
    "re8ch/mobile-device-remote-operations": 1482162258,
    "re8ch/user-hub": 1386797500,
    "re8ch/emprico": 1461281689,
    "re8ch/comfy-cloud": 1427102412,
}


def _check(ok):
    if not ok:
        raise ValueError("invalid GitHub handoff or receipt")


def scope_for(repository):
    """Return only broker scopes already granted to the owner worker."""
    _check(type(repository) is str and repository.isascii() and repository.lower() in _IDS)
    slug = repository.lower()
    if slug == edits.REPO:
        return edits.REPO
    scope = f"re8ch/id-{_IDS[slug]}"
    _check(scope in edits.PRODUCTS)
    return scope


def send(client, target, body, request_key):
    """Use owner_worker.connect(scope_for(repository)). Caller authenticates the
    work order and serializes each key. A failed POST/readback is ambiguous.
    Reconcile using the same target, body and key, never a fresh key.
    """
    _check(callable(client) and type(target) is dict
           and set(target) == {"repository", "number", "kind"})
    agent = getattr(client, "agent", None)
    _check(type(agent) is str and agent in identity.AGENT_BOTS)
    expected = identity.account(agent)
    scope = scope_for(target["repository"])
    slug = target["repository"].lower()
    number, kind = target["number"], target["kind"]
    _check(type(number) is int and 0 < number <= 2147483647 and kind in ("issue", "pr"))
    _check(type(request_key) is str and re.fullmatch("[0-9a-f]{64}", request_key))
    _check(type(body) is str and body.strip() and len(body) <= 8192
           and "<!--" not in body and not edits.SENSITIVE.search(body)
           and not re.search(r"[\x00-\x08\x0b-\x1f\x7f]|\b(?:token|password|secret|api_key)\s*[:=]", body, re.I))
    _check(getattr(client, "scope", edits.REPO) == scope)
    root = getattr(client, "root", "/repos/" + edits.REPO)
    _check(type(root) is str and root.isascii() and root.lower() == "/repos/" + slug)
    repo = client("GET", root, None)
    _check(isinstance(repo, dict) and repo.get("id") == _IDS[slug]
           and repo.get("full_name") == root[7:])
    path = f"{root}/issues/{number}"
    web = f"https://github.com/{root[7:]}/{'pull' if kind == 'pr' else 'issues'}/{number}"
    thread = client("GET", path, None)
    _check(isinstance(thread, dict) and thread.get("number") == number
           and thread.get("html_url") == web and ("pull_request" in thread) == (kind == "pr")
           and thread.get("state") == "open" and thread.get("locked") is False)

    marker = f"<!-- 8i-coordinator-v1:{request_key} -->"
    message = marker + "\n" + body

    def verify(row):
        _check(isinstance(row, dict) and type(row.get("id")) is int and row["id"] > 0)
        actor = row.get("user")
        _check(identity.matches(actor, expected)
               and row.get("body") == message and row.get("issue_url") == "https://api.github.com" + path
               and row.get("html_url") == f"{web}#issuecomment-{row['id']}")
        return row["id"]

    comments = path + "/comments"
    found = None
    for page in range(1, 11):
        rows = client("GET", f"{comments}?per_page=100&page={page}", None)
        _check(type(rows) is list and len(rows) <= 100)
        for row in rows:
            _check(isinstance(row, dict) and type(row.get("body")) is str)
            if marker in row["body"]:
                _check(found is None)
                found = verify(row)
        if len(rows) < 100:
            break
    else:
        raise ValueError("incomplete GitHub comment history")

    cid = found or verify(client("POST", comments, {"body": message}))
    receipt = client("GET", f"{root}/issues/comments/{cid}", None)
    _check(verify(receipt) == cid)
    return dict(id=cid, url=receipt["html_url"], request_key=request_key, replayed=found is not None)
