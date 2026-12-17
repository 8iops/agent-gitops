"""Bound issue handoff. Only signed workload claims can select a role."""
import json
import os
import re
from urllib.parse import urlencode
from urllib.request import Request, build_opener

from .inspect_consumer import ENVIRONMENTS
from .installer import NoRedirect, require

AUD = "https://auth.re8ch.com/auth/v1/job-decision"


def target(binding, url):
    repo = binding["org"] + "/" + binding["repo"]
    match = re.fullmatch(r"https://github\.com/([\w.-]+/[\w.-]+)/issues/([1-9][0-9]*)", url)
    require(match and match[1] == repo)
    return repo, int(match[2])


def authorize(slug, binding):
    repo, number = target(binding, os.environ["ISSUE_URL"])
    require(os.environ["GITHUB_REF"] == "refs/heads/main")
    opener = build_opener(NoRedirect())
    url = os.environ["ACTIONS_ID_TOKEN_REQUEST_URL"]
    require(url.startswith("https://"))
    request = Request(url + ("&" if "?" in url else "?") + urlencode({"audience": AUD}),
                      headers={"Authorization": "Bearer " + os.environ["ACTIONS_ID_TOKEN_REQUEST_TOKEN"]})
    with opener.open(request, timeout=15) as response:
        token = json.load(response)["value"]
    with opener.open(Request(AUD, data=b"", headers={"Authorization": "Bearer " + token}), timeout=15) as response:
        grant = json.load(response)
    require(grant == {"environment": ENVIRONMENTS[slug], "run": os.environ["GITHUB_RUN_ID"],
                      "sha": os.environ["GITHUB_SHA"], "consumer": binding["org"],
                      "repository": repo, "issue": "*", "app": str(binding["app_id"]),
                      "operation": "reply"})
    return repo, number


def pages(api, path):
    page = 1
    while True:
        rows = api("GET", f"{path}?per_page=100&page={page}", None)
        yield from rows
        if len(rows) < 100:
            break
        page += 1



BOTS = {"pulsar-of-8i": 368608246, "redshift-of-8i": 368608369}


def addressed(row):
    match = re.match(r"^@(pulsar-of-8i|redshift-of-8i)(?:\[bot\])?(?=\s|$)", row["body"].strip(), re.I)
    if not match:
        return None
    dest = match[1].lower()
    user = row["user"]
    if user["type"] == "User" and row["author_association"] in {"OWNER", "MEMBER", "COLLABORATOR"}:
        return dest
    if user["type"] != "Bot":
        return None
    for name, uid in BOTS.items():
        if name != dest and user["login"] == name + "[bot]" and user["id"] == uid:
            return dest
    return None


def receipt(cid, slug):
    # Existing replies retain their marker even when GitHub renames the author.
    return f"<!-- eighti:mention:{cid}:{ENVIRONMENTS[slug]} -->"


def scan():
    import datetime as dt
    import subprocess
    repo = "pillars-infra/network-gitops"
    since = (dt.datetime.now(dt.timezone.utc) - dt.timedelta(hours=2)).isoformat(timespec="seconds")
    def read(path):
        return json.loads(subprocess.check_output(["gh", "api", "repos/" + repo + path]))
    rows = read("/issues/comments?" + urlencode(dict(sort="created", direction="desc", since=since, per_page=100)))
    for row in reversed(rows):
        slug = addressed(row)
        if not slug or row["created_at"] < since[:19]:
            continue
        if any(r["user"]["id"] == BOTS[slug] and r["body"].endswith(receipt(row["id"], slug)) for r in rows):
            continue
        number = int(row["issue_url"].split("/")[-1])
        issue = read(f"/issues/{number}")
        if issue["state"] != "open" or "pull_request" in issue:
            continue
        subprocess.run(["gh", "workflow", "run", "8i-issue-collaboration.yml", "--ref", "main",
                        "-f", "mode=mention", "-f", "recipient=" + ENVIRONMENTS[slug],
                        "-f", "comment_id=" + str(row["id"]),
                        "-f", f"issue_url=https://github.com/{repo}/issues/{number}"], check=True)


def handoff(api, slug, task):
    repo, number = task
    root = "/repos/" + repo
    path = root + "/issues/" + str(number)
    issue = api("GET", path, None)
    require(issue["number"] == number and issue["state"] == "open" and "pull_request" not in issue)
    require(issue["html_url"] == f"https://github.com/{repo}/issues/{number}")
    marker = f"<!-- eighti:issue:{issue['id']}:v1 -->"
    source = None
    mode = os.environ.get("WAKE_MODE", "pair")
    if mode == "mention":
        cid = int(os.environ["SOURCE_COMMENT"])
        source = api("GET", root + "/issues/comments/" + str(cid), None)
        require(source["id"] == cid and source["issue_url"] == "https://api.github.com" + path
                and addressed(source) == slug)
        marker = receipt(cid, slug)
    elif mode == "handoff":
        require(slug == "pulsar-of-8i")
        marker = f"<!-- eighti:handoff:{issue['id']} -->"
    previous = {row["user"]["login"]: row for row in pages(api, path + "/comments")
                if row["body"].endswith(marker)}
    actor = slug + "[bot]"
    if actor in previous:
        return {"task": "already-replied", "comment": previous[actor]["id"]}
    if slug == "pulsar-of-8i":
        related = set()
        for event in pages(api, path + "/timeline"):
            source = (event.get("source") or {}).get("issue") or {}
            if source.get("pull_request") and source.get("repository_url") == "https://api.github.com" + root:
                related.add(source["number"])
        summary = []
        for pr in sorted(related):
            value = api("GET", root + "/pulls/" + str(pr), None)
            summary.append(f"#{pr} " + ("已合并" if value.get("merged") else value["state"]))
        scope = "关联 PR 的当前状态为 " + "、".join(summary) if summary else "时间线里还没有找到本仓库关联的 PR"
        body = f"{scope}。请 Redshift 独立检查默认分支上的执行结果，确认还有哪些验证待做。"
    else:
        prior = source or previous.get("pulsar-of-8i[bot]")
        require(slug == "redshift-of-8i" and prior)
        branch = api("GET", root, None)["default_branch"]
        runs = api("GET", root + "/actions/runs?" + urlencode({"branch": branch, "per_page": 20}), None)
        latest = {}
        for run in runs["workflow_runs"]:
            latest.setdefault(run["workflow_id"], run)
        passed = sum(r["conclusion"] == "success" for r in latest.values())
        links = [f"[运行 {r['id']}](https://github.com/{repo}/actions/runs/{r['id']})"
                 for r in latest.values() if r["conclusion"] != "success"]
        body = (f"复核 [原评论]({issue['html_url']}#issuecomment-{prior['id']})。"
                f"默认分支最近 20 次运行涉及 {len(latest)} 个工作流，其中 {passed} 个最近一次通过。"
                + ("待核对 " + "、".join(links) + "。" if links else "")
                + "这些结果只说明分支检查状态，本任务的验收仍需单独确认。")
    if mode == "handoff" or (source and source["user"]["type"] == "User"):
        peer = next(name for name in BOTS if name != slug)
        body = f"@{peer}[bot] " + body
    elif source:
        body = body.replace("。请 Redshift 独立检查默认分支上的执行结果，确认还有哪些验证待做。", "。")
    body += "\n\n" + marker
    created = api("POST", path + "/comments", {"body": body})
    row = api("GET", root + "/issues/comments/" + str(created["id"]), None)
    require(row["body"] == body and row["user"]["login"] == actor and
            row["issue_url"] == "https://api.github.com" + path)
    return {"task": "reply", "issue": number, "comment": row["id"]}
