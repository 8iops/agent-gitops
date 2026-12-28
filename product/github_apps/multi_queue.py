"""Product-only, single-flight repair queue. A claim is never reissued."""
import hashlib
import json
import os
import re
import secrets
import time

from . import owner_queue as q
from .owner_links import SLOT_PREFIX as PREFIX, inactive

ORDER = "8i-multi-v1\n"
SLOT = "heads/8i-multi-slot"
WORKING = "agent:working"
EXCLUDE = re.compile(
    r"\b(?:security|cve|exploit|vulnerabilit\w*|auth(?:z|n|entication|orization|enticate|orize|enticated|orized)?|oauth\w*|permission\w*|"
    r"passwords?|secrets?|credentials?|tokens?|encryption|billing|payments?|"
    r"deploy\w*|infra(?:structure)?|kubernetes|k8s|terraform|gitops|docker\w*|"
    r"workflows?|pipelines?|ci/cd|governance|guidelines?|policy|policies|"
    r"discussion\w*|planning|roadmap|proposals?|rfc|brainstorm\w*|"
    r"feature request|enhancement|epic|wontfix|duplicate|blocked|on hold|"
    r"invalid issue|already (?:fixed|resolved)|no longer reproducible)\b|"
    r"\.github/|agents\.md|agenttown|depends on|blocked by|prerequisites?:|明确前置|前置任务|"
    r"安全|漏洞|鉴权|认证|授权|权限|密钥|密码|支付|部署|集群|基建|治理|工作流|规划|"
    r"讨论|路线图|提案|调研|研究|任务池|需求池|已解决|已修复|已关闭|暂缓|重复工单", re.I)
# Ignore only operational uses in prose. Labels and other occurrences still veto.
RFC3339_REFERENCE = re.compile(r"\brfc[ \t]+3339\b", re.I)
DUPLICATE_BEHAVIOR = re.compile(
    r"\bduplicate(?=[ \t]+(?:submissions?|jobs?|requests?)\b)|"
    r"\bretry[ \t]+on[ \t]+(?:a[ \t]+)?duplicate\b"
    r"(?=[ \t]*(?:$|[.,;!?)]|(?:incorrectly|fails?|returns?|causes?|must|should)\b))",
    re.I | re.M)
REPAIR = re.compile(
    r"\b(?:bug|defect|regression|fix(?:es|ed)?|incorrect(?:ly)?|wrong|unexpected(?:ly)?|"
    r"fails?|failed|failure|error|crash(?:es)?|broken|missing|mismatch|cannot|"
    r"misreport\w*|miscount\w*|rejects?|ignores?|drops?|loses?|leaks?|"
    r"returns? (?:null|empty)|does not|doesn't|isn't|not working)\b|"
    r"修复|报错|错误|异常|崩溃|失效|丢失|无法|失败|误判|误报|不生效|未生效|不正确|缺陷|回归", re.I)


def task_for(issue, working=False, reasons=None):
    def skip(reason):
        if reasons is not None:
            reasons.append(reason)

    """Short untrusted natural-language bug reports only, without credentials."""
    title = issue.get("title")
    body = issue.get("body") or ""
    if not isinstance(title, str) or not isinstance(body, str) or not title.strip() or not body.strip():
        return skip("missing_text")
    labels = {x["name"].lower() for x in issue["labels"]}
    if (issue["state"] != "open" or issue.get("locked") or "pull_request" in issue
            or issue["assignees"] or (WORKING in labels) != working
            or q.READY in labels or labels & {"8i:product", "do not automate", "agent:blocked"}):
        return skip("state_or_assignment")
    task = title + "\n\n" + body
    # A dataset schema correction may explicitly exclude secrets and mention
    # deployment *evidence*. Neither phrase authorizes deployment or data export.
    dataset = bool(re.search(r"\b(dataset|corpus)\b", title, re.I)
                   and re.search(r"\bschemas?\b", body, re.I)
                   and re.search(r"immutable (identifiers|ids)", body, re.I)
                   and re.search(r"\[ \]", body))
    checked = DUPLICATE_BEHAVIOR.sub(" ", title + "\n\n" + RFC3339_REFERENCE.sub("RFC3339", body))
    if dataset:
        checked = re.sub(r"(?im)^[-*] (?:secrets?|credentials?)(?:,? (?:credentials?|private topology|"
                         r"and|raw telemetry))* (?:are|must be) excluded\.?$", "", checked)
        checked = re.sub(r"(?i)\b(?:deployment evidence references|[0-9,]+ discussions)\b", "", checked)
    if len(task.encode()) > 12288:
        return skip("oversize")
    if EXCLUDE.search(checked + "\n" + "\n".join(labels)):
        return skip("restricted_scope")
    if not (dataset or REPAIR.search(task) or "bug" in labels):
        return skip("no_defect_signal")
    if any(not c.isprintable() and c not in "\n\t\r" for c in task):
        return skip("non_printable")
    return task


def merged_mention(api, related, number, url):
    """An incidental mention in a merged PR is not an active or closing repair."""
    pr = related.get("number")
    if (type(pr) is not int or pr <= 0 or related.get("state") != "closed"
            or not (related.get("pull_request") or {}).get("merged_at")
            or related.get("html_url") != f"https://github.com/{q.REPO}/pull/{pr}"):
        return False
    owner, repo = q.REPO.split("/")
    result = api("POST", "/graphql", {"query": """
        query($owner:String!, $repo:String!, $number:Int!) {
          repository(owner:$owner, name:$repo) {
            pullRequest(number:$number) {
              url state headRefName closingIssuesReferences(first:100) { totalCount nodes { url } }
            }
          }
        }""", "variables": dict(owner=owner, repo=repo, number=pr)})
    if result.get("errors"):
        return False
    candidate = result["data"]["repository"]["pullRequest"]
    if (not candidate or candidate["state"] != "MERGED" or candidate["url"] != related["html_url"]
            or not candidate["headRefName"] or candidate["headRefName"] == f"8i/repair-{number}"):
        return False
    refs = candidate["closingIssuesReferences"]
    return len(refs["nodes"]) == refs["totalCount"] and all(
        link and link["url"] and link["url"] != url for link in refs["nodes"])


def review(api, number, working):
    """Resolve the exact current Issue, approved author and absence of linked PRs."""
    if q.SCOPE == q.REPO:
        return None
    url = q.valid_issue(number)
    issue = api("GET", f"{q.ROOT}/issues/{number}", None)
    task = task_for(issue, working)
    user = issue["user"]
    if (not task or issue["number"] != number or issue["html_url"] != url
            or user["type"] != "User" or not re.fullmatch("[A-Za-z0-9-]+", user["login"])):
        return None
    from owner_edits import SENSITIVE
    if SENSITIVE.search(task):
        return None
    perm = api("GET", f"{q.ROOT}/collaborators/{user['login']}/permission", None)
    if perm["role_name"] not in ("admin", "maintain") or perm["user"]["id"] != user["id"]:
        return None
    response = api("POST", "/graphql", {"query": q.QUERY, "variables": {"number": number}})
    q.require(not response.get("errors"))
    repo = response["data"]["repository"]
    branch, item = repo["defaultBranchRef"], repo["issue"]
    if (not item or item["url"] != url or item["state"] != "OPEN"
            or item["assignees"]["totalCount"]
            or item["closedByPullRequestsReferences"]["totalCount"] or branch["name"] != "main"):
        return None
    if item["lastEditedAt"] is not None:
        # A maintainer correcting their own report is still the sole author.
        # Refuse incomplete history, other editors and inconsistent snapshots.
        query = q.QUERY.replace("lastEditedAt", "lastEditedAt title body "
            "userContentEdits(first:10){totalCount nodes{editor{... on User{databaseId}}}}")
        result = api("POST", "/graphql", {"query": query, "variables": {"number": number}})
        if result.get("errors"):
            return None
        latest = result["data"]["repository"]["issue"] or {}
        edits = latest.get("userContentEdits") or {}
        nodes = edits.get("nodes") or []
        if (latest.get("lastEditedAt") != item["lastEditedAt"]
                or latest.get("title") != issue["title"] or latest.get("body") != issue["body"]
                or not 1 <= len(nodes) == edits.get("totalCount") or len(nodes) > 10
                or any(((row or {}).get("editor") or {}).get("databaseId") != user["id"]
                       for row in nodes)):
            return None
    revision = branch["target"]["oid"]
    q.require(re.fullmatch(q.HEX40, revision))
    for event in q.pages(api, f"/issues/{number}/timeline"):
        if event["event"] in ("closed", "merged", "connected"):
            return None
        if event["event"] == "cross-referenced" and not working:
            related = (event.get("source") or {}).get("issue") or {}
            if not related or ("pull_request" in related and not merged_mention(api, related, number, url)):
                return None
        if event["event"] == "commented" and (event.get("body") or "").startswith(
                ("8i-order-v1\n", ORDER)) and not working:
            return None
    q.require(type(issue["id"]) is int and issue["id"] > 0)
    return dict(issue=number, revision=revision, approval=str(issue["id"]), project=q.PROJECT,
                url=url, multi=True, task_sha256=hashlib.sha256(task.encode()).hexdigest()), task


def valid(api, state):
    if not state or state.get("multi") is not True:
        return False
    fresh = review(api, state["issue"], True)
    return bool(fresh and all(state.get(k) == v for k, v in fresh[0].items()))


def superseded(api, state):
    # Keep the claim ref as the permanent deduplication key. An in-flight
    # handoff still needs its signed receipt reconciled.
    return (state.get("multi") is True and "consumed" not in state
            and inactive(api, q.REPO, state))


def active(api):
    """A failed/unknown task stays fenced, but releases capacity after 30 minutes."""
    for row in q.pages(api, "/git/matching-refs/heads/8i-claims/"):
        match = re.fullmatch(r"refs/heads/8i-claims/issue-([1-9][0-9]*)", row["ref"])
        if match:
            state = q.status(api, int(match[1]))
            if state and state["state"] != "complete" and state["expires"] + 1500 > time.time():
                if superseded(api, state):
                    continue
                return state
    return None


def pending(api):
    state = active(api)
    if (state and state.get("multi") is True and state["state"] == "unconfirmed"
            and "consumed" not in state):
        return state
    return None


def slot(api):
    try:
        row = api("GET", q.ROOT + "/git/ref/" + SLOT, None)
    except RuntimeError as exc:
        if str(exc) == "GitHub GET failed (404)":
            return None
        raise
    oid = row["object"]["sha"]
    q.require(row["ref"] == "refs/" + SLOT and re.fullmatch(q.HEX40, oid))
    commit = api("GET", q.ROOT + "/git/commits/" + oid, None)
    q.require(commit["message"].startswith(PREFIX))
    return dict(json.loads(commit["message"][len(PREFIX):]), oid=oid)


def acquire(api, old, state):
    """Compare-and-swap across *different* candidate Issues as well as one Issue."""
    parent = old["oid"] if old else state["revision"]
    tree = api("GET", q.ROOT + "/git/commits/" + parent, None)["tree"]["sha"]
    record = {k: state[k] for k in ("issue", "fence", "expires")}
    commit = dict(message=PREFIX+json.dumps(record), parents=[parent], tree=tree)
    oid = api("POST", q.ROOT + "/git/commits", commit)["sha"]
    q.require(re.fullmatch(q.HEX40, oid))
    try:
        if old:
            api("PATCH", q.ROOT + "/git/refs/" + SLOT, dict(sha=oid, force=False))
        else:
            api("POST", q.ROOT + "/git/refs", dict(ref="refs/"+SLOT, sha=oid))
    except RuntimeError as exc:
        if not re.fullmatch(r"GitHub (POST|PATCH) failed \((409|422)\)", str(exc)):
            raise
        current = slot(api)
        if not current or current["oid"] == parent:
            raise
        return False
    return slot(api)["oid"] == oid


def dispatch(api, agent, history=None):
    q.require(agent in q.AGENTS and q.SCOPE != q.REPO)
    old = slot(api)
    current = active(api)
    if current:
        return current if current.get("multi") and "consumed" not in current else None
    if old and old["expires"] > time.time():
        previous = q.status(api, old["issue"])
        if not previous or (previous["state"] != "complete" and
                            (previous["fence"] != old["fence"] or not superseded(api, previous))):
            return None
    for issue in q.pages(api, "/issues", state="open", sort="created", direction="asc"):
        if "pull_request" in issue:
            continue
        reasons = []
        if not task_for(issue, reasons=reasons):
            print(json.dumps(dict(issue=issue["number"], skipped=reasons[0])))
            continue
        number = issue["number"]
        if q.head(api, number):
            print(json.dumps(dict(issue=number, skipped="existing_claim")))
            continue
        candidate = review(api, number, False)
        if not candidate:
            print(json.dumps(dict(issue=number, skipped="review_gate")))
            continue
        if os.getenv("GITHUB_EVENT_NAME") in ("push", "schedule", "workflow_dispatch"):
            try:
                runs = api("GET", q.ROOT + "/actions/workflows/owner-dispatch.yml/runs?event=issues&per_page=100", None)
                missed = next((r["id"] for r in runs["workflow_runs"]
                               if r["display_title"] == issue["title"] and r["conclusion"] == "skipped"), None)
                print(json.dumps(dict(issue=number, skipped_title_match=missed, action="recover_unclaimed")))
            except RuntimeError:
                print("::warning::Wakeup history unavailable")
        fields, task = candidate
        state = dict(fields, state="unconfirmed", agent=agent, fence=secrets.token_hex(16),
                     expires=int(time.time()) + q.LEASE_SECONDS)
        refs = history(api, task) if history else []
        if refs:
            state['history_sha256'] = hashlib.sha256(json.dumps(refs, sort_keys=True).encode()).hexdigest()
        if not acquire(api, old, state):
            return None
        saved = q.advance(api, None, state)
        if not saved or review(api, number, False) != candidate:
            return None
        route = f"{q.ROOT}/issues/{number}"
        api("POST", route+"/labels", {"labels": [WORKING]})
        if not valid(api, saved) or q.head(api, number) != saved["oid"]:
            return None
        order = {k: state[k] for k in ("issue", "agent", "fence", "revision")}
        order["task"] = task
        if refs:
            order["history"] = refs
        body = ORDER + json.dumps(order, ensure_ascii=False, separators=(",", ":"))
        comment = api("POST", route+"/comments", dict(body=body))
        q.require(comment["user"]["login"] == "github-actions[bot]" and comment["body"] == body)
        return saved
    return None
