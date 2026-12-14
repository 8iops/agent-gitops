"""Bound issue handoff. Only signed workload claims can select a role."""
import json
import os
import re
from urllib.parse import urlencode
from urllib.request import Request, build_opener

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
    require(grant == {"environment": slug, "run": os.environ["GITHUB_RUN_ID"],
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


def handoff(api, slug, task):
    repo, number = task
    root = "/repos/" + repo
    path = root + "/issues/" + str(number)
    issue = api("GET", path, None)
    require(issue["number"] == number and issue["state"] == "open" and "pull_request" not in issue)
    require(issue["html_url"] == f"https://github.com/{repo}/issues/{number}")
    marker = f"<!-- eighti:issue:{issue['id']}:v1 -->"
    previous = {row["user"]["login"]: row for row in pages(api, path + "/comments")
                if row["body"].endswith(marker)}
    actor = slug + "[bot]"
    if actor in previous:
        return {"task": "already-replied", "comment": previous[actor]["id"]}
    if slug == "8i-pulsar":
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
        prior = previous.get("8i-pulsar[bot]")
        require(slug == "8i-redshift" and prior)
        branch = api("GET", root, None)["default_branch"]
        runs = api("GET", root + "/actions/runs?" + urlencode({"branch": branch, "per_page": 20}), None)
        latest = {}
        for run in runs["workflow_runs"]:
            latest.setdefault(run["workflow_id"], run)
        passed = sum(r["conclusion"] == "success" for r in latest.values())
        links = [f"[运行 {r['id']}](https://github.com/{repo}/actions/runs/{r['id']})"
                 for r in latest.values() if r["conclusion"] != "success"]
        body = (f"复核 [Pulsar 的交接]({issue['html_url']}#issuecomment-{prior['id']})。"
                f"默认分支最近 20 次运行涉及 {len(latest)} 个工作流，其中 {passed} 个最近一次通过。"
                + ("待核对 " + "、".join(links) + "。" if links else "")
                + "这些结果只说明分支检查状态，本任务的验收仍需单独确认。")
    body += "\n\n" + marker
    created = api("POST", path + "/comments", {"body": body})
    row = api("GET", root + "/issues/comments/" + str(created["id"]), None)
    require(row["body"] == body and row["user"]["login"] == actor and
            row["issue_url"] == "https://api.github.com" + path)
    return {"task": "reply", "issue": number, "comment": row["id"]}
