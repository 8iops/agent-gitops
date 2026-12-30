"""Single-repository work arbitration for a trusted main-branch Actions workflow.

The shared claim is a Git ref. Never force-update or delete it. Each transition
creates a distinct single-parent commit with an unchanged tree. Two siblings
cannot both fast-forward the same ref. An unconfirmed dispatch is not retried.
Only the caller holding the first successful reserve result may submit a turn.
"""
import argparse
import json
import os
from pathlib import Path
import re
import secrets
import time
from urllib.parse import urlencode

from .installer import github_api
from .owner_links import branch_name, branch_param

REPO = "8iops/agent-gitops"
SCOPE = REPO
DEFAULT_BRANCH = "main"
PROJECT = 'project:runtime'
if os.getenv('OWNER_PRODUCT') == '1':
    import sys
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'runtime/agent-town'))
    from owner_edits import register
    REPO = os.environ['GITHUB_REPOSITORY']
    SCOPE = register(REPO.split('/')[0].lower() + '/id-' + os.environ['GITHUB_REPOSITORY_ID'], REPO)
    PROJECT = '8i:product'
    # The signed product workflow binds this to github.event.repository.default_branch.
    DEFAULT_BRANCH = branch_name(os.environ.get("OWNER_DEFAULT_BRANCH", "main"))
BRANCH_PARAM = branch_param(DEFAULT_BRANCH)
ROOT = "/repos/" + REPO
from .owner_identity import WORKERS
AGENTS = WORKERS
READY = "8i:ready"
LEASE_SECONDS = 300
PREFIX = "8i owner queue v1\n"
HEX40 = r"[a-f0-9]{40}"
QUERY = '''query($number:Int!){repository(owner:"8iops",name:"agent-gitops"){
defaultBranchRef{name target{oid}}
issue(number:$number){state url lastEditedAt assignees(first:1){totalCount}
labels(first:100){totalCount nodes{name}}
closedByPullRequestsReferences(first:1){totalCount}}
}}'''


QUERY = QUERY.replace('owner:"8iops",name:"agent-gitops"', 'owner:"%s",name:"%s"' % tuple(REPO.split('/')))


def require(ok):
    if not ok:
        raise ValueError("unexpected queue context")


def valid_issue(number):
    require(type(number) is int and 0 < number < 2**31)
    return f"https://github.com/{REPO}/issues/{number}"


def pages(api, path, **params):
    page, seen = 1, set()
    while True:
        query = urlencode(dict(params, per_page=100, page=page))
        data = api("GET", ROOT + path + "?" + query, None)
        require(isinstance(data, list))
        if data:
            key = json.dumps(data[0], sort_keys=True)
            require(key not in seen)
            seen.add(key)
        yield from data
        if len(data) < 100:
            return
        page += 1


def projects():
    if SCOPE != REPO:
        return {PROJECT}
    policy = json.loads((Path(__file__).resolve().parents[2] / "governance/context.json").read_text())
    require(policy["repository"] == REPO)
    return {p["label"] for p in policy["requirementProjects"]}


def eligible(api, number, working=False):
    url = valid_issue(number)
    response = api("POST", "/graphql", {"query": QUERY, "variables": {"number": number}})
    require(not response.get("errors"))
    repo = response["data"]["repository"]
    branch, issue = repo["defaultBranchRef"], repo["issue"]
    require(branch["name"] == DEFAULT_BRANCH and re.fullmatch(HEX40, branch["target"]["oid"]))
    if (not issue or issue["url"] != url or issue["state"] != "OPEN"
            or issue["assignees"]["totalCount"] or issue["closedByPullRequestsReferences"]["totalCount"]):
        return None
    labels = {r["name"] for r in issue["labels"]["nodes"]}
    project = labels & projects()
    if (issue["labels"]["totalCount"] != len(labels) or len(project) != 1
            or READY not in labels or ("agent:working" in labels) != working):
        return None
    event = None
    for row in pages(api, f"/issues/{number}/events"):
        if row["event"] in ("labeled", "unlabeled") and row["label"]["name"] == READY:
            event = row
    if not event or event["event"] != "labeled":
        return None
    if issue["lastEditedAt"] is not None:
        return None
    actor = event.get("actor") or {}
    login = actor.get("login", "")
    if actor.get("type") != "User" or not re.fullmatch("[A-Za-z0-9-]+", login):
        return None
    perm = api("GET", f"{ROOT}/collaborators/{login}/permission", None)
    if perm["role_name"] not in ("admin", "maintain") or perm["user"]["id"] != actor["id"]:
        return None
    require(type(event["id"]) is int and event["id"] > 0)
    # GitHub event IDs may exceed JavaScript's safe integer range.
    return dict(issue=number, revision=branch["target"]["oid"], approval=str(event["id"]),
                project=project.pop(), url=url)


def ref(number):
    valid_issue(number)
    return f"heads/8i-claims/issue-{number}"


def head(api, number):
    name = ref(number)
    try:
        row = api("GET", ROOT + "/git/ref/" + name, None)
    except RuntimeError as exc:
        if str(exc) == "GitHub GET failed (404)":
            return None
        raise
    require(row["ref"] == "refs/" + name and row["object"]["type"] == "commit")
    oid = row["object"]["sha"]
    require(re.fullmatch(HEX40, oid))
    return oid


def status(api, issue):
    number = issue
    oid = head(api, number)
    if not oid:
        return None
    commit = api("GET", ROOT + "/git/commits/" + oid, None)
    msg = commit["message"]
    require(commit["sha"] == oid and msg.startswith(PREFIX) and len(msg) < 2000)
    state = json.loads(msg[len(PREFIX):])
    require(state["issue"] == number and state["url"] == valid_issue(number)
            and state["agent"] in AGENTS and state["project"] in projects()
            and state["state"] in ("leased", "unconfirmed", "complete")
            and re.fullmatch(HEX40, state["revision"])
            and re.fullmatch("[a-f0-9]{32}", state["fence"])
            and re.fullmatch("[a-f0-9]{32}", state["transition"])
            and re.fullmatch("[1-9][0-9]*", state["approval"]) and type(state["expires"]) is int)
    return dict(state, oid=oid)


def advance(api, old, state):
    number = state["issue"]
    name = ref(number)
    parent = old["oid"] if old else state["revision"]
    tree = api("GET", ROOT + "/git/commits/" + parent, None)["tree"]["sha"]
    require(re.fullmatch(HEX40, tree))
    record = dict(state, transition=secrets.token_hex(16))
    record.pop("oid", None)
    body = dict(message=PREFIX + json.dumps(record, sort_keys=True), parents=[parent], tree=tree)
    oid = api("POST", ROOT + "/git/commits", body)["sha"]
    require(re.fullmatch(HEX40, oid))
    try:
        if old:
            api("PATCH", ROOT + "/git/refs/" + name, {"sha": oid, "force": False})
        else:
            api("POST", ROOT + "/git/refs", {"ref": "refs/" + name, "sha": oid})
    except RuntimeError as exc:
        # A competing update may win. Do not swallow policy or validation errors.
        if not re.fullmatch(r"GitHub (POST|PATCH) failed \((409|422)\)", str(exc)):
            raise
        winner = head(api, number)
        if winner is None or winner == parent:
            raise
        return None
    if head(api, number) != oid:
        return None
    return dict(record, oid=oid)


def available(old, item):
    if not old:
        return True
    if old["state"] == "leased":
        return old["expires"] <= int(time.time())
    return old["state"] == "complete" and old["approval"] != item["approval"]


def scan(api, number=None):
    rows = ([dict(number=number)] if number is not None else
            pages(api, "/issues", labels=READY, state="open", sort="created", direction="asc"))
    for row in rows:
        if "pull_request" in row:
            continue
        item = eligible(api, row["number"])
        if item:
            old = status(api, item["issue"])
            if available(old, item):
                yield item, old


def claim(api, agent, issue=None):
    require(agent in AGENTS)
    for item, old in scan(api, issue):
        state = dict(item, state="leased", agent=agent, fence=secrets.token_hex(16),
                     expires=int(time.time()) + LEASE_SECONDS)
        saved = advance(api, old, state)
        if saved:
            return dict(saved, claimed=True)
    return {"claimed": False}


def reserve(api, agent, issue, fence):
    old = status(api, issue)
    if (not old or old["agent"] != agent or old["fence"] != fence or old["state"] != "leased"
            or old["expires"] <= int(time.time())):
        return {"reserved": False}
    fresh = eligible(api, issue)
    if (not fresh or any(old[k] != v for k, v in fresh.items())
            or old["expires"] <= int(time.time())):
        return {"reserved": False}
    saved = advance(api, old, dict(old, state="unconfirmed"))
    return dict(saved, reserved=True) if saved else {"reserved": False}


def finish(api, agent, issue, fence, receipt):
    """Only invoke after the trusted operator verifies the final bounded receipt."""
    require(re.fullmatch("[a-zA-Z0-9_.:-]{1,120}", receipt))
    old = status(api, issue)
    require(old and old["agent"] == agent and old["fence"] == fence)
    if old["state"] == "complete":
        require(old["receipt"] == receipt)
        return {"finished": True, "replay": True}
    require(old["state"] == "unconfirmed")
    saved = advance(api, old, dict(old, state="complete", receipt=receipt))
    return {"finished": bool(saved), "replay": False}


def require_trusted_workflow():
    require(os.getenv("GITHUB_ACTIONS") == "true" and os.getenv("GITHUB_REPOSITORY") == REPO
            and os.getenv("GITHUB_REF") == "refs/heads/" + DEFAULT_BRANCH
            and (os.getenv("GITHUB_EVENT_NAME") in ("schedule", "workflow_dispatch", "issues", "issue_comment") or
                 (SCOPE != REPO and os.getenv("OWNER_PEER") == "1" and os.getenv("GITHUB_EVENT_NAME") == "push")))


def main():
    parser = argparse.ArgumentParser()
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("scan")
    commands.add_parser("status").add_argument("issue", type=int)
    for name in ("claim", "reserve", "finish"):
        sub = commands.add_parser(name)
        sub.add_argument("agent", choices=AGENTS)
        sub.add_argument("issue", type=int, nargs="?" if name == "claim" else None)
        if name != "claim":
            sub.add_argument("fence")
        if name == "finish":
            sub.add_argument("receipt")
    args = vars(parser.parse_args())
    command = args.pop("command")
    if command not in ("scan", "status"):
        require_trusted_workflow()
    api = github_api(os.environ["GH_TOKEN"])
    if command == "scan":
        result = {"candidates": [item for item, _ in scan(api)]}
    else:
        result = dict(claim=claim, reserve=reserve, finish=finish, status=status)[command](api, **args)
    print(json.dumps(result, separators=(",", ":")))


if __name__ == "__main__":
    main()
